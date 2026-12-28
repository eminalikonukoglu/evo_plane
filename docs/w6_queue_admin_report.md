# W6 — Tek Kuyruk, Motor İşçisi ve Yönetim Paneli (v0.12.0)

Tarih: 2026-12-21 · Sürüm: 0.12.0 · Kapsam: senaryo partisi + CSV köprüsü
(`scenarios/batch.py`), SQLite tek kuyruk (`engine/store.py`), kuyruktan çeken
motor işçisi (`engine/worker.py`), motor süreçlerinden ayrı HTTP yönetim paneli
(`admin/server.py`, `admin/assets.py`) ve gerçek JSBSim uçuşlarıyla uçtan uca
demo.

## 1. Özet

| Teslim | Ne yapar | Kanıt |
|--------|----------|-------|
| **Senaryo partisi + CSV** (`scenarios/batch.py`) | Eksenlerden tam çarpım (factorial) ya da ağırlıklı örneklem (weighted); varsayılan eksenler mevcut 1500 köşelik grid ile **birebir aynı** senaryoları üretir; CSV dışa/içe aktarma, satır bazlı hata raporu, `probability` kolonu | `tests/test_scenario_batch.py` (11 test); CLI `python -m scenarios.batch` |
| **Kuyruk** (`engine/store.py`) | SQLite (WAL) tek dosya: `batches`, `jobs`, `workers`; atomik `claim` + lease, süresi dolan lease kurtarma, retry, iptal, reuse, istatistik | `tests/test_queue_store.py` (11 test) |
| **Motor işçisi** (`engine/worker.py`) | Uzun ömürlü süreç: kuyruktan parça (chunk) çeker, `Tier1Runner` (gerçek JSBSim + PX4 ikizi) ile koşturur, `flight_summary`'yı kuyruğa + `runs/` dizinine yazar | `tests/test_engine_worker.py` (10 test, sahte runner); gerçek demo (aşağıda) |
| **Yönetim paneli** (`admin/server.py` + `admin/assets.py`) | Motorlardan **ayrı** HTTP sunucusu + tek sayfa HTML: Panel (dashboard), Senaryo Listesi (oluşturucu + CSV yükle/indir), Değerlendirme (`metrics.evaluate` özeti, RCA, outcome, tablo, iş detayı + telemetri grafiği), Kuyruk | `tests/test_admin_server.py` (9 test, gerçek HTTP); headless Edge ekran görüntüleri |
| **Test** | **338 test yeşil** (önceki 297 + 41), `ruff check .` temiz | — |

Komutlar:

```powershell
# 1) Yönetim paneli (ayrı süreç) — tarayıcı: http://127.0.0.1:8765/
.venv\Scripts\python -m admin.server --queue artifacts\w6_queue\queue.sqlite3 --runs-root artifacts\w6_runs --port 8765

# 2) Motor (ayrı terminal; istenildiği kadar açılabilir — hepsi aynı kuyruğa bakar)
.venv\Scripts\python -m engine.worker --workers 5 --chunk 10 --poll 1.0 --telemetry
.venv\Scripts\python -m engine.worker --workers 1 --chunk 2 --poll 0.5 --worker-id ikinci-motor

# 3) CSV'yi terminalden de üret / doğrula (panel gerekmeden)
.venv\Scripts\python -m scenarios.batch --preset full --out senaryolar.csv
.venv\Scripts\python -m scenarios.batch --check senaryolar.csv
```

Akış: **panel** kuyruğa yazar (senaryo listesi üret / CSV yükle / CSV indir) →
**motorlar** kuyruktan sahiplenip koşar → **panel** değerlendirmeyi HTML'de
gösterir. Panel ile motor yalnız kuyruk dosyası ve `runs/` dizini üzerinden
konuşur; biri kapanınca diğeri çalışmaya devam eder.

## 2. Senaryo üretim motoru: `scenarios/batch.py`

Mevcut `ScenarioGenerator` (grid + MC) ve `gen_mission_scenarios` API'leri
**değişmedi**. Yeni modül:

- **Eksenler** (hepsi liste; eksik anahtar varsayılandan gelir):
  `speeds_kt` (0–80), `directions_deg` (0–360), `mass_fractions` (0 = boş ağırlık
  … 1 = MTOW, >1 MTOW çarpanı), `cg_offsets_m`, `failure_types`,
  `severities` (0–1; yalnız `none` dışı türlere uygulanır), `onset_phases`
  (6 şema değeri: takeoff, climb, cruise, descent, approach, landing; **boş =
  eski grid gibi türün kritik-faz dağılımından tohumlu çizim**).
- **Modlar:**
  - `factorial` — tam çarpım. Varsayılan eksenler: 5 hız × 5 yön × 4 kütle ×
    3 CG × (1 `none` + 4 tür × 1 şiddet × 1 otomatik faz) = **1500**; aynı tohumla
    `ScenarioGenerator.build_grid_corners()` kayıtlarıyla **birebir aynı**
    (yalnız `scenario_id` ön eki `g`; testli). Şiddet/faz listelenirse çarpıma
    girer: `1 + 4 × len(severities) × len(onset_phases)` arıza varyantı.
  - `weighted` — ağırlıklı örneklem (`count` zorunlu); eksen başına ağırlık
    listesi (`weights`), seçim `random.Random(seed)` ile deterministik.
- **`probability`** — üretim modeli olasılığı: eksen ağırlıklarının (varsayılan eşit)
  çarpımı × P(arıza türü) × (otomatik çizilen başlangıç fazı için) P(faz | tür).
  Açık `onset_phases` listesiyle tam çarpımda toplam 1'e eşittir; `onset_phases`
  boşken her (hız, yön, kütle, CG, tür) hücresine tek faz çekildiğinden toplam < 1'dir
  (varsayılan eksenler, seed 42: ≈0,413 — beklenen katkı Σ P²; W6.2 notu, §12).
- **Güvenlik sınırı:** tam çarpım / örnek sayısı > 200 000 → `ValueError`
  (yanlışlıkla milyonlarca satır üretilmez; panel tahmini gösterir).
- **Gust/shear/margin** mevcut üreticinin kurallarıyla aynı yardımcılardan:
  `gust = min(wind_max×0.5, 0.15×hız)`, shear `hız ≥ 15 kt`, `top_alt 600 m`,
  MTOW üstü kütlede `payload.margin_kg = kütle − MTOW`.
- **Etiket:** insan-okur kısa etiket (`w20 d90 m1 cg+0 engine s1 approach`).

### CSV sözleşmesi (`CSV_COLUMNS`)

| Kolon | Zorunlu | Not |
|-------|---------|-----|
| `scenario_id` | hayır | Boşsa içerik özetinden `c-<8 hex>`; yalnız `A-Z a-z 0-9 _ . : -`, ≤80 karakter; parti içinde tekil |
| `label`, `notes` | hayır | Panel/kuyruk üst verisi (senaryo şemasına girmez) |
| `probability` | hayır | Boş ya da ≥ 0 sayı |
| `seed` | hayır | Varsayılan 42 (içe aktarımda `default_seed`) |
| `profile` | hayır | Varsayılan `full_mission` |
| `wind_speed_kt`, `wind_direction_deg` | **evet** | — |
| `wind_gust_kt` | hayır | Boşsa üretici formülü |
| `wind_shear_enabled`, `wind_shear_top_alt_m` | hayır | Boşsa üretici kuralı / 600 |
| `mass_kg` | **evet** | > 0 |
| `cg_offset_m` | hayır | Varsayılan 0 |
| `failure_type` | **evet** | `none, engine, flap_gear, cg_shift, sensor_noise` |
| `failure_onset_phase` | hayır | Varsayılan `cruise`; `descent` dahil 6 değer |
| `failure_severity` | hayır | Boşsa `none → 0`, diğer → 1 |
| `payload_margin_kg` | hayır | Boşsa MTOW üstünde `kütle − MTOW`, değilse yazılmaz |
| `phases_json` | hayır | Boşsa `full_mission` için kanonik 6 faz; kanonik olmayan fazlar burada korunur |

- **Dışa aktarma:** UTF-8 **BOM'lu** (Excel uyumlu), `\r\n`; float'lar Python
  `repr` (en kısa birebir tur biçimi) → `dışa aktar → içe aktar` senaryoyu
  **birebir** geri verir (testli; `gen_mission_scenarios` MC kayıtlarının ondalık
  hassasiyeti dahil).
- **İçe aktarma:** her satır bağımsız doğrulanır (iç kurallar + `jsonschema`
  varsa `scenario.schema.json` v1.1.0). Hatalı satırlar
  `{row, scenario_id, errors[]}` olarak raporlanır; geçerli satırlar parti olur.
  Başlıkta zorunlu kolon eksikse ya da başlık yoksa `ValueError`.
- Normalizasyon notu: `scenarios.models.Failure` başlangıç fazını 5 değerle
  sınırlar (`descent` yok); şema v1.1.0 ve koşumcu `descent`'i kabul eder. Batch
  modülü kayıtları sözlük olarak kurar, model sınıflarına dokunmaz.

## 3. Kuyruk: `engine/store.py` (SQLite WAL, `w6_queue/1`)

Tek kuyruk tek bir SQLite dosyasıdır (varsayılan
`artifacts/w6_queue/queue.sqlite3`). Admin paneli (yazıcı) ve engine'ler
(tüketici) aynı dosyaya bağlanır:

- `PRAGMA journal_mode=WAL`, `busy_timeout=30 sn`, `foreign_keys=ON`;
  tüm yazmalar `BEGIN IMMEDIATE` (tek yazıcı, kısa işlemler) — okuyucular
  beklemez.
- **`meta`** — `schema_version` (`w6_queue/1`; farklı sürümlü dosya açık hatayla
  reddedilir), `created_at`, `default_def` (kuyruğun varsayılan tanım paketi).
- **`batches`** — `batch_id` (`b<UTC zaman>-<4 hex>`), `label`, `notes`,
  `source` (`generated`/`csv`/`manual`), `seed`, `mode`, `axes_json`,
  `scenario_count`, `def_hash`, `def_json` (aircraft_def + autopilot_def +
  options), `options_json`, `meta_json` (ör. CSV içe aktarım hata sayısı).
- **`jobs`** — senaryo başına bir satır: `scenario_json`, `scenario_hash`
  (içerik özeti: `scenario_id`/`seed` hariç SHA-256), `def_hash`, `label`,
  `notes`, `probability`, `priority`, `status`, `attempts`, `max_attempts`,
  `lease_token`, `lease_expires_at`, `worker_id`, `available_at`, `error`,
  `reused`, sonuç alanları (`outcome`, `max_g`, `failure_reasons_json`,
  `summary_json`, `wall_s`, `run_dir`), zaman damgaları.
- **`workers`** — engine kayıtları: `pid`, `host`, `status`
  (`idle`/`running`/`stopped`), `heartbeat_at`, `current_job`, sayaçlar.

**Durumlar:** `pending → running → done | failed`; `pending → canceled`;
`failed | canceled → pending` (retry). `done` + `reused=1`: aynı fiziksel
senaryo + aynı tanım paketiyle daha önce koşulmuş iş (sonuç kopyalanır, uçuş
koşulmaz).

| İşlem | Davranış |
|-------|----------|
| `claim(limit, worker_id, lease_s)` | Tek işlemde: (a) lease'i dolmuş `running` işler kurtarılır — deneme hakkı varsa `pending`, bittiyse `failed` ("lease süresi doldu"); (b) `pending` ve `available_at ≤ now` işler öncelik (büyük önce) + id sırasıyla seçilir, `running` yapılır (`attempts+1`, lease token = `worker_id:<hex>`, `lease_expires_at = now + lease_s`). İki engine aynı işi alamaz. |
| `renew_lease(ids, token, lease_s)` | Uzun parça koşumundan hemen önce lease uzatılır. |
| `complete(id, token, summary, run_dir, wall_s)` | Yalnız `running` + doğru token ise `done`; `outcome ∈ {full_success, partial_success, failure}` doğrulanır, `max_g` / `failure_reasons` / `summary_json` yazılır. Token uyuşmazsa `False`. |
| `fail(id, token, error, retry=True, retry_delay_s=0)` | `attempts < max_attempts` ise `pending` (`available_at = now + gecikme`), değilse `failed`. |
| `retry_job(id)` / `retry_failed(batch_id=None)` | `failed`/`canceled` → `pending` (deneme sayacı sıfır). |
| `cancel_job(id)` / `cancel_batch(id)` | Yalnız `pending` işler `canceled` (`running` iptal edilmez). |
| `delete_batch(id)` | Çalışan (`running`) iş varsa `ValueError`; yoksa parti + işleri silinir. |
| `retry_job` / `create_batch(reuse=True)` | Reuse yalnız `done` işler arasında `(scenario_hash, def_hash)` eşleşmesiyle aranır. |
| `stats(now, stale_s)` | Durum/outcome sayaçları, oranlar, `avg_max_g`, `avg_wall_s` (reuse hariç), `done_last_60s`, `oldest_pending_age_s`, `workers_alive`. |
| `list_batches()`, `list_jobs(filtreler)`, `get_job(id)`, `evaluation_inputs(batch_id)` | Panel sorguları; `list_jobs` senaryo alanlarının kısa özetini (`scenario_brief`) taşır, büyük `scenario_json` taşımaz. |

**Tanım paketi (`def_hash`):** `{aircraft_def, autopilot_def, options}`;
`options = {use_twin_commands: bool (varsayılan True), cruise_speedup: float
(varsayılan 1.0)}`. Normalize edilmiş paketin SHA-256'sı `def_hash`'tir;
kazanç ya da seçenek değişince reuse eşleşmesi kırılır.

## 4. Motor işçisi: `engine/worker.py`

```
python -m engine.worker --queue artifacts\w6_queue\queue.sqlite3 ^
    --workers 5 --chunk 10 --poll 1.0 --lease 600 --retry-delay 5 ^
    --runs-dir artifacts\w6_runs [--telemetry] [--once] [--max-chunks N] [--idle-exit S] [--worker-id ID]
```

| Parametre | Anlam |
|-----------|-------|
| `--workers` | Varsayılan `Tier1Runner`'ın işçi süreç sayısı (1 = aynı süreçte seri koşum, JSBSim bir kez yüklenir) |
| `--chunk` | Tek `claim`'de sahiplenilecek iş sayısı (parti başına ayrı koşulur) |
| `--poll` | Kuyruk boşken bekleme (sn) |
| `--lease` / `--retry-delay` | Lease süresi / başarısız işin yeniden denenmeden önce beklemesi (sn) |
| `--runs-dir` | Çıktı kökü: `<runs>/<batch_id>/summaries/<scenario_id>.json`, `--telemetry` ile `<runs>/<batch_id>/telemetry/<scenario_id>.csv` |
| `--once` | Kuyruk boşalınca çık (drain-and-exit; gecikmeli retry bekleyenleri bekler) |
| `--max-chunks` / `--idle-exit` | N parça sonra çık / S sn boşta kalınca çık (0 = kapalı) |
| `--telemetry` | 100 Hz telemetri CSV'lerini de yaz (panelde grafik) |

Döngü: `claim` → partiye göre grupla (her parti kendi `autopilot_def` +
`options`'ıyla koşar) → `runner.run(scenarios, "", autopilot_def,
telemetry_dir=…, use_twin_commands=…, cruise_speedup=…)` → özetleri
`scenario_id` ile eşle → her iş için özet dosyası + `complete`. Runner istisnası
parçadaki tüm işleri `fail(retry=True)` yapar; özet dönmeyen iş de aynı yolla
denenir (deneme hakkı bitince `failed`). Geçersiz `flight_summary` (ör. bilinmeyen
`outcome`) retry'sız `failed` olur. Kalp atışı her döngüde `workers` tablosuna
yazılır (panel `alive` bayrağını 30 sn eşiğiyle hesaplar).

Varsayılan runner `runner_jsbsim.runner.Tier1Runner`'dır (tembel import; testler
`runner=` ile sahte koşumcu enjekte eder).

## 5. Yönetim paneli: `admin/server.py` + `admin/assets.py`

```
python -m admin.server --queue artifacts\w6_queue\queue.sqlite3 --runs-root artifacts\w6_runs --port 8765
    [--host 127.0.0.1] [--token SIR] [--stale-s 30] [--open] [--verbose]
```

- `ThreadingHTTPServer` + tek sayfa HTML (harici bağımlılık yok; gömülü CSS/JS).
- Varsayılan bağlantı `127.0.0.1`; `--token` verilirse tüm uçlar `X-Admin-Token`
  başlığı ya da `?token=` ister (sayfa token'ı JS'e gömer; CSV indirme bağlantısı
  `?token=` taşır). Gövde sınırı 32 MB; telemetri yolu `safe_name` ile kısıtlanır.
- Sayfa sekmeleri: **Panel**, **Senaryo Listesi**, **Değerlendirme**, **Kuyruk**;
  hash yönlendirme (`#tab=eval&batch=<id>&job=<id>` doğrudan bağlantı).

| Uç | Yöntem | Gövde / Not |
|----|--------|-------------|
| `/` | GET | Tek sayfa HTML |
| `/api/health`, `/api/defaults` | GET | Sağlık; varsayılan tanım paketi, `DEFAULT_AXES`, presetler, CSV kolonları, sınırlar |
| `/api/state` | GET | `queue` (stats), `workers`, `batches` (sayaçlarla), `default_def`, `server` |
| `/api/batches/estimate` | POST | `{mode, count, axes}` → kombinasyon + kırılım + süre tahmini (`uçuş/sn = 0.44`, 5 işçi ölçümü) |
| `/api/csv/export` | POST | `{mode, count, seed, axes, weights}` → CSV (BOM'lu, indirme) |
| `/api/batches/generate` | POST | `{label, notes, mode, count, seed, axes, weights, enqueue, reuse, priority, max_attempts, def?}` → parti; `enqueue=false` → parti hazır (işler `canceled`; `retry-failed` ile başlatılır) |
| `/api/batches/import` | POST | `{label, notes, csv, enqueue, reuse, seed, …}` → doğrula, parti oluştur; hatalı satırlar `errors[]` (ilk 200) |
| `/api/batches/<id>/csv` | GET | Partinin CSV'si (indirme) |
| `/api/batches/<id>/evaluation` | GET | `counts`, `evaluated`, `outcomes`, `metrics` (**`metrics.evaluate(summaries, 0, scenarios=…)`** → tam/yarı/kaza oranı, `max_g_p99`, `tailstrike_rate`, `rca`), `top_failure_reasons`, `max_g {min, mean, max}`, `rows` |
| `/api/batches/<id>/retry-failed` · `/cancel` · `/delete` | POST | Toplu retry / bekleyenleri iptal / sil (çalışan iş varsa 409) |
| `/api/jobs?status=&outcome=&search=&batch_id=&limit=&offset=` | GET | İş özetleri (limit 1–2000) |
| `/api/jobs/<id>` | GET | Tam kayıt: senaryo + `flight_summary` + `run_dir` |
| `/api/jobs/<id>/telemetry` | GET | 100 Hz CSV → `{columns, rows (≤500, seyreltilmiş), total, stride}`; dosya yoksa 404 |
| `/api/jobs/<id>/retry` · `/cancel` | POST | Tekil retry (failed/canceled) / iptal (pending); uygun değilse 409 |
| `/api/queue/retry-failed` | POST | Tüm hatalı/iptalleri yeniden kuyruğa al |

**Değerlendirme sekmesi:** kartlar (değerlendirilen, tam/yarı başarısız oranı,
max G p99, tailstrike, bekleyen/koşan), RCA etiketleri (fiziksel/kontrol),
başarısızlık sebepleri barları, outcome dağılımı, filtreli/aranabilir tablo
(satıra tıkla → iş detayı: senaryo alanları, `flight_summary` JSON'u ve
telemetri grafiği: İrtifa / AGL / Hız / Yük faktörü nz).

## 6. Gerçek uçtan uca demo (kanıt)

2026-12-21, gerçek JSBSim + PX4 ikizi; varsayılan tanım paketi
(`AircraftDefinition.example()` + `DEFAULT_AUTOPILOT_DEF`; `options =
{use_twin_commands: true, cruise_speedup: 1.0}`; `def_hash 8797ba1c55fe…`).

1. Panel `artifacts/w6_queue/queue.sqlite3` ile başlatıldı; API üzerinden:
   - **Parti 1 (üretilmiş, 6 senaryo):** hız {0, 20, 40} kt × yön 90° × kütle
     1.0 MTOW × CG 0 × arıza {none, engine} → `b20261221-135556-d4e5`.
   - **Parti 2 (CSV, 4 senaryo):** `/api/csv/export` ile hız {10, 30} kt × yön 0°
     × arıza {none, flap_gear} CSV'si indirildi (`artifacts/w6_demo/scenarios_export.csv`),
     `/api/batches/import` ile içe aktarıldı → `b20261221-135556-0603`.
2. Aynı kuyruğa **iki motor** ayrı süreç olarak bakındı:
   - `demo-engine-A`: `--workers 2 --chunk 3 --telemetry --idle-exit 6`
   - `demo-engine-B`: `--workers 1 --chunk 2 --telemetry --idle-exit 6`

| Ölçüm | Parti 1 (üretilmiş, 6) | Parti 2 (CSV, 4) |
|-------|------------------------|------------------|
| Tamamlanan | 6 / 6 (pending 0, hata 0) | 4 / 4 |
| Outcome | 6 tam başarı (%100) | 4 tam başarı (%100) |
| max G p99 | 4.443 (min 3.899 · ort 4.124) | 4.601 (min 4.175 · ort 4.388) |
| Tailstrike | %0 | %0 |
| Telemetri | iş #1: 76.001 satır → 497 satır (stride 153), 12 kolon | iş #7: 76.001 satır → 497 satır |

- Kuyruk toplamı: **10 iş · 10 done · 0 failed · 0 canceled**; son 60 sn hız 10
  uçuş/dk; iş kaydı `wall_s` yalnız tek işlik parçalarda dolu (7.7–8.1 sn —
  gerçek tek-uçuş süresiyle uyumlu), çok işlik parçalarda boş bırakıldı.
- Motorlar: **A 6 iş / 2 parça** (15.5 sn + 15.9 sn), **B 4 iş / 2 parça**
  (15.8 sn + 15.8 sn); ikisi de kuyruğu paylaşarak farklı işler aldı; 6 sn boşta
  kalınca `idle_exit` ile kapandı. Toplam duvar ~42 sn (10 uçuş, iki motor).
- Panelin tüm sekmeleri headless Edge ile doğrulandı: Panel (sayaçlar, işçi
  tablosu, partiler), Senaryo Listesi (eksenler, presetler, canlı tahmin
  "1.500 kombinasyon · ≈56,8 dk"), Değerlendirme (kartlar, RCA, outcome, tablo),
  Değerlendirme + iş detayı (senaryo tablosu, `flight_summary`, telemetri
  grafiği), Kuyruk (10 iş, aksiyonlar). `node --check` JS sözdizimi temiz.
- Artefaktlar (gitignored): `artifacts/w6_queue/queue.sqlite3`,
  `artifacts/w6_runs/<batch>/{summaries/*.json, telemetry/*.csv}` (10 özet +
  10 telemetri CSV), `artifacts/w6_demo/{scenarios_export.csv, state.json,
  verify.json}`, `artifacts/w6_engine_A/B.log`.

**Dürüst okuma:** 10/10 tam başarı bu küçük partinin sonucudur; evrim ya da
genel başarı oranı iddiası değildir (bu partide `engine` ve `flap_gear` arızalı
senaryolar da tam başarı verdi). max G ≈ 3.9–4.6, hedef ≤ 3.0'ın üzerindedir
(W4/W5 bulgularıyla tutarlı). Demo, **kuyruk → motor → sonuç → değerlendirme**
boru hattının gerçek uçuşlarla çalıştığını gösterir.

## 7. Testler

| Dosya | Test | Kapsam |
|-------|------|--------|
| `tests/test_scenario_batch.py` | 11 | Varsayılan eksenlerin 1500 grid ile birebir eşleşmesi; şiddet/faz eksenli çarpım; kırılım/sayaç/validasyon; ağırlıklı mod (determinizm, olasılık); CSV tur gidiş-dönüşü (birebir senaryo + etiket + olasılık, kararlı biçim); kanonik olmayan `phases_json`; minimal başlıkla varsayılan türetim + satır hataları; şema/iç doğrulama; `gen_mission_scenarios` sarmalı; CLI üret/doğrula/çıkış kodları |
| `tests/test_queue_store.py` | 11 | Parti ekleme + iki bağlantının ayrık claim'i; öncelik sırası; validasyon; tanım özeti + seçenekler; complete/fail/retry/lease expiry (kurgusal saat); `renew_lease`; iptal/toplu retry/silme (running engeli); reuse (aynı senaryo+tanım → kopya; farklı tanım/`reuse=False` → pending); işçi kaydı/alive/istatistik; filtreler/arama/sayfalama; şema sürümü reddi |
| `tests/test_engine_worker.py` | 10 | Sahte runner ile drain (5 iş / chunk 2 → 3 çağrı), tanım+seçeneklerin geçişi, özet dosyaları, worker kaydı; telemetri dizini; runner istisnası → retry → başarı; `--once` + gecikmeli retry (sanal saat); eksik özet → 2 deneme → failed; geçersiz özet → retry'sız failed; karışık partilerin tanımlarına göre gruplanması; `max_chunks`/boş kuyruk/`idle_exit`; süresi dolmuş lease kurtarma; `safe_name`; CLI (`--help`, boş kuyruk `--once`, geçersiz argüman) |
| `tests/test_admin_server.py` | 9 | Gerçek HTTP (thread + `urllib`): sayfa/health/defaults; estimate (metin eksen dahil) + CSV dışa aktarma + üret/kuyruk + güvenlik sınırı; `enqueue=false` → retry/cancel/delete/404/409; CSV içe aktarma (geçerli + bozuk satır, yalnız bozuk → 400, eksik kolon → 400); tamamlanmış işlerle değerlendirme (`metrics.evaluate` oranları, RCA, sebepler, satırlar, filtreler) + iş detayı + telemetri (12 satır); 1200 satırın 500'e seyreltilmesi + telemetrisiz iş 404; bekleyen iş cancel/retry/toplu retry + işçi durumu; token yetkisi (başlık/query/401) + bilinmeyen uç/bozuk gövde/eksen hataları |

Toplam: **338 test yeşil** (297 + 41). `ruff check .` temiz.

## 8. Sözleşmeler ve sahiplik

- `contracts/schemas/` (7 donmuş şema) **değişmedi**; `test_contracts.py` yeşil.
  `contracts/OWNERSHIP.toml` yalnız A1 satırına `engine/*` ve `admin/*`
  eklendi (tek yazar; çakışma yok); `pyproject.toml` paket listesine `engine*`,
  `admin*` eklendi; sürüm 0.12.0 (`pyproject.toml`, `CITATION.cff`).
- CSV biçimi ve kuyruk şeması bu raporda sözleşme olarak tanımlandı; ileride
  donmuş JSON şemasına terfi ettirilecekse sürüm + rapor kuralına tabidir
  (ör. `scenario_batch` 1.0.0, `queue_job` 1.0.0).
- `plan.md` §14.2 klasör haritasına `engine/` ve `admin/` eklendi.

## 9. Dürüst sınırlar ve bilinen açıklar

1. **Uçuş fiziği:** Motor `Tier1Runner` kullanır; JSBSim uçağı her zaman
   paket-içi `f16` modelidir. `aircraft_def` tanım paketinde taşınır ve
   `def_hash`'e girer ama Tier-1 uçuşunu değiştirmez (W4/W5'teki durumun aynısı);
   uçuşa etki eden `autopilot_def` ve `options`'tır (`use_twin_commands`,
   `cruise_speedup`).
2. **Parça başına Pool:** `Tier1Runner` her çağrıda yeni `multiprocessing.Pool`
   kurar (workers > 1 ve birden çok görev). Küçük `chunk` değerlerinde süreç
   açma maliyeti baskındır; üretimde `chunk` 10–20 önerilir. `workers=1`'de
   havuz kurulmaz, aynı süreçte seri koşar (JSBSim bir kez yüklenir).
3. **`wall_s`:** `flight_summary` şeması duvar süresi taşımaz; kuyruk işi
   `wall_s`'i yalnız tek işlik parçada (parça süresi) ya da özette `wall_s`
   sayısal ise doldurur; çok işlik parçalarda `NULL` kalır (uydurma bölme yok).
4. **`--once`:** "sahiplenilebilir iş yok VE bekleyen yok" iken çıkar; başka
   motorlarda `running` olan işleri beklemez (tasarım).
5. **Tek makine:** SQLite dosya kilidi yerel disk içindir; ağ paylaşımı (SMB)
   önerilmez. Kuyruk binlerce eşzamanlı yazıcı için tasarlanmadı (yazmalar kısa
   ve tek yazıcılı).
6. **Güvenlik:** Panel varsayılan `127.0.0.1`; token basit paylaşılan sırdır,
   TLS yoktur — ağa açılacaksa ters vekil arkasına alınmalıdır.
7. **Değerlendirme:** `metrics.evaluate(summaries, 0, scenarios=…)` çağrılır;
   kuyruk işleri nesil zinciri olmadığından `plateau` nötr dolgudur ve
   `generation=0`'dır. RCA kuralları senaryo bağlamıyla çalışır.
8. **Olasılık kolonu:** `probability` üretim modeli olasılığıdır (eksen ağırlıkları ×
   P(tür) × P(faz | tür)); otomatik faz çiziminde partinin toplamı 1'den küçüktür
   (W6.2'den itibaren faz ağırlığı dahil; §12). Ağırlıklı modda aynı kombinasyon
   birden çok kez gelebilir (satır başına ayrı kimlik).
9. **CSV:** `phases_json` boşsa `full_mission` için kanonik fazlar yazılır, diğer
   profillerde `phases` yazılmaz; aynı `scenario_id` parti içinde iki kez
   olamaz (satır hatası); `scenario_id` boşsa içerikten `c-<8 hex>` türetilir.
10. **Değişmeyen:** `run-gens` zinciri (W5 davranışı), sözleşme şemaları,
    timelapse/w5 vitrini bu dalgada değiştirilmedi.

## 10. Dosya listesi

- **Yeni:** `scenarios/batch.py`, `engine/__init__.py`, `engine/store.py`,
  `engine/worker.py`, `engine/README.md`, `admin/__init__.py`,
  `admin/assets.py`, `admin/server.py`, `admin/README.md`,
  `tests/test_scenario_batch.py`, `tests/test_queue_store.py`,
  `tests/test_engine_worker.py`, `tests/test_admin_server.py`,
  `docs/w6_queue_admin_report.md`.
- **Değişen:** `contracts/OWNERSHIP.toml`, `pyproject.toml`, `CITATION.cff`,
  `CHANGELOG.md`, `README.md`, `plan.md`, `scenarios/README.md`.
- **Gitignored çıktılar:** `artifacts/w6_queue/`, `artifacts/w6_runs/`,
  `artifacts/w6_demo/`, `artifacts/w6_engine_A/B.log`, `artifacts/w6_admin.log`.

## 11. W6.1 (v0.13.0) — sertleştirme dalgası (5 ajan, 2 dalga)

W6 kapanışındaki yüksek etkili eksikler kapatıldı. Dalga 1 (paralel): **A1** engine, **A3** panel arayüzü, **A4** `engine/tools.py`, **A5** e2e test + demo betiği; dalga 2: **A2** admin API + `admin/evaluation.py`. Sözleşme şemaları değişmedi; `engine/`, `admin/` A1 sahipliğinde kaldı.

### 11.1 Kuyruk şeması `w6_queue/2` + otomatik migration (`engine/store.py`)

- `jobs` yeni kolonları: `cancel_requested INTEGER NOT NULL DEFAULT 0`, `infra_failure INTEGER NOT NULL DEFAULT 0`.
- Açılışta `meta.schema_version == "w6_queue/1"` olan dosya otomatik yükseltilir (`PRAGMA table_info(jobs)` → eksik `ALTER TABLE … ADD COLUMN`, `schema_version → w6_queue/2`); bilinmeyen sürüm yine `ValueError`. Gerçek dosya `artifacts/w6_queue/queue.sqlite3` (v1) açılışta `w6_queue/2` oldu; 10 done iş ve sayaçlar korundu.
- Yeni/değişen metotlar: `request_cancel(job_id)` → `"canceled"` (pending) | `"cancel_requested"` (running) | `None`; `cancel_running(job_id, lease_token=…)`; `is_cancel_requested(job_id)`; `touch_worker(worker_id, status=…, current_job=…)` (yalnız kalp atışı/durum/güncel iş; sayaçlara dokunmaz); `complete(…, infra_failure=False)` (True → `infra_failure=1`, `error="altyapı hatası (watchdog/istisna düşmesi?)"`); `claim` yalnız `cancel_requested=0` işleri alır; `_reclaim_expired` iptal istenmiş `running` işleri `canceled`a düşürür; `retry_job`/`retry_failed` bayrakları sıfırlar; `list_jobs`/`get_job` çıktılarına `cancel_requested`, `infra_failure`; `stats["infra_failures"]`.

### 11.2 Motor işçisi (`engine/worker.py`)

- **Heartbeat thread'i:** runner çağrısı sürerken daemon thread her `heartbeat_interval_s` (varsayılan 10 sn, `--heartbeat-interval`, ≤0 kapalı) kendi bağlantısıyla (`QueueStore(path, timeout_s=2.0)`) `touch_worker` çağırır → 30 sn'yi aşan chunk'ta motor panelde canlı kalır. `:memory:` kuyrukta thread başlamaz; thread hataları yutulur.
- **Kooperatif iptal:** runner'dan önce ve sonra `is_cancel_requested` kontrolü; iptal istenmiş iş `cancel_running` ile `canceled` yapılır, özeti yazılmaz, `jobs_canceled` sayılır (runner istisna yolunda da). İptal, parça sınırında (runner çağrısı bitince) etkili olur.
- **Telemetri politikası:** `--telemetry-mode {all,failed,first,none}` (varsayılan `none`; eski `--telemetry` = `all`), `--telemetry-first N` (varsayılan 1), `--telemetry-gzip`. `failed` → yalnız `outcome != "full_success"` (veya `infra_failure`) işlerin dosyası kalır; `first` → parti telemetri dizinindeki mevcut dosyalar korunarak ilk N (restart dayanıklı); `gzip` → kalan `.csv` → `.csv.gz` (orijinal silinir).
- **Altyapı hatası:** `outcome == "failure"` + `failure_reasons` boş + `max_g == 0.0` → `infra_failure=True` ile `complete` (özet değiştirilmez; `error` notu düşülür).

### 11.3 Yönetim paneli API (`admin/server.py`) + `admin/evaluation.py`

- `AdminApp(defs_root="artifacts")` + CLI `--defs-root`: `discover_def_bundles` → `__default__` + `artifacts` altındaki `*_run/autopilot_def.json` (+ kardeş `aircraft_def.json`) paketleri (`def_key` = dizin adı, çakışırsa göreli yol; `label`, `def_hash`, `options`, `autopilot_name`, `generation`, `aircraft_id`, `source`). `/api/defaults.def_presets` (`bundle` alanı olmadan) + `defs_root`. Gerçek depoda `gen0_run … gen4_run` (W5 zinciri) keşfedildi; `gen0_run` `def_hash`'i varsayılanla aynı (taban), `gen1_run … gen4_run` farklı.
- `generate`/`import`: `def_key` (bilinmiyorsa 400) + `options_override {use_twin_commands?, cruise_speedup?}` (kopyada uygulanır, doğrulanır); `batch_meta["def_key"]`.
- `POST /api/jobs/<id>/cancel`: pending → `canceled`, running → `cancel_requested` (200), done/failed/canceled → 409, yoksa 404.
- Telemetri ucu: `telemetry/<safe>.csv` ya da `.csv.gz` (gzip ile okunur, `compressed` alanı); seyreltme/`total`/`stride` aynı.
- `/api/batches/<id>/evaluation`: `infra_failures`, `weighted` (`weighted_metrics`: `evaluated`, `probability_mass`, ağırlıklı `full_success_rate`/`partial_success_rate`/`failure_rate`/`avg_max_g`, `unweighted_full_success_rate`; olasılık kütlesi 0 ise `None`).
- Yeni uçlar: `GET /api/batches/<id>/breakdown` — boyutlar: `wind_speed_kt` (0–10, 10–20, 20–30, 30–40, 40+), `wind_direction_deg` (baş / yan / kuyruk), `mass_kg` (≤ MTOW / > MTOW aşırı yük), `failure_type`, `failure_onset_phase`; kova: `n, evaluated, full_success, partial_success, failure, full_success_rate, avg_max_g, probability_sum, weighted_full_success_rate`. `GET /api/compare?a=&b=` — `a`/`b` özetleri + `deltas` (B − A); eksik parametre 400, bilinmeyen parti 404.

### 11.4 Panel arayüzü (`admin/assets.py`)

- Senaryo Listesi: **Tanım paketi** seçici (`__default__` + keşfedilen paketler; seçenek metni `label · def_key · def_hash`), `twin komutları (use_twin_commands)` onay kutusu, `cruise_speedup` alanı, seçili paketin bilgisi (`autopilot · nesil · kaynak · twin · speedup`); seçim `generate` ve `import` gövdesine `def_key` + `options_override` olarak gider.
- Değerlendirme: **Ağırlıklı tam başarı** kartı (olasılık kütlesi, ağırlıksız oran, ort. ağırlıklı max G); **Altyapı şüpheli** kartı; **Kırılım** kartı (boyut başına Kova | n | Değ. | Tam başarı | Ort. max G | Ağırlıklı); **Karşılaştır** seçici + `⇄ Karşılaştır` → A/B/Fark (B−A) tablosu (iyi/kötü renkli, oranlarda `pp`, max G'de sayı farkı).
- Kuyruk + Değerlendirme: `running` işler için **iptal iste** (yanıt `cancel_requested` → "İptal istendi — motor parçayı bitirince uygular"), `iptal istendi` ve `altyapı?` rozetleri, iş detayında `altyapı`/`iptal` satırları.

### 11.5 Panelsiz araçlar (`engine/tools.py`)

`python -m engine.tools stats --queue Q [--json]` · `enqueue-csv --queue Q --csv FILE --label L [--enqueue|--no-enqueue] [--reuse|--no-reuse] [--priority N] [--max-attempts N] [--seed N] [--autopilot-def FILE] [--aircraft-def FILE] [--use-twin-commands|--no-twin-commands] [--cruise-speedup X]` · `enqueue-generate … [--preset full|small] [--speeds …] … [--mode factorial|weighted] [--count N]` · `purge --queue Q [--older-than-days N] [--statuses done,failed,canceled] [--runs-root DIR] (--dry-run | --yes)`. `purge` yalnız `pending`/`running` işi olmayan ve tüm işleri terminal durumda olan, `created_at` eşiğinden eski partileri siler; `runs-root` yalnız kök altındaki `safe_name(batch_id)` dizinini kaldırır. Varsayılan tanım kuyrukta yoksa `--autopilot-def` ister (net Türkçe hata, çıkış 2).

### 11.6 Testler ve kanıtlar

| Dosya | W6 | W6.1 | Kapsam (yeni) |
|-------|----|------|----------------|
| `tests/test_queue_store.py` | 11 | **18** | `request_cancel`/`cancel_running`, claim'in iptal-istenmiş işi almaması, lease + cancel, `complete(infra_failure=True)`, `touch_worker`, v1→v2 migration |
| `tests/test_engine_worker.py` | 10 | **20** | heartbeat thread'i, kooperatif iptal, telemetri `all/failed/first/none/gzip`, `infra_failure` tespiti ve normal failure ayrımı |
| `tests/test_admin_server.py` | 9 | **19** | `def_presets` + `defs_root=None` + çakışma anahtarı, `def_key`/`options_override` (generate/import, hatalar), running/done/pending iptal, `.csv.gz` telemetri, `infra_failures`+`weighted`, `breakdown`, `compare` |
| `tests/test_admin_evaluation.py` | — | **15** | `weighted_metrics`, `breakdown` (kova sınırları, pending hariç, ağırlıklı), `compare_evaluations` (delta, None yayılımı) |
| `tests/test_engine_tools.py` | — | **10** | `enqueue_csv`/`enqueue_generated`/`resolve_def_bundle`/`purge_batches` + CLI çıkış kodları |
| `tests/test_w6_e2e.py` | — | **3** | İki worker thread'i aynı kuyruktan (tekil koşum), CSV yeniden içe aktarımda 9/9 reuse + değerlendirme, durum/iş/telemetri |
| **Toplam** | **338** | **393** | `ruff check .` temiz |

**Gerçek uçuşlu W6.1 demosu** (`python scripts/w6_demo.py --flights 4 --engines 2 --telemetry-mode all`; `artifacts/w6_demo_run/`):

```
Parti      : b20261221-150746-6966 · 4 senaryo · bekleyen 4 · reuse 0 · hızlar [0.0, 20.0]
Motorlar   : 2 süreç · chunk=2 · workers/motor=1 · telemetri=all  → çıkış kodları [0, 0]
Kuyruk     : toplam 4 · done 4 · failed 0 · pending 0 · running 0 · canceled 0 · reused 0
İşçiler    : demo-1 (stopped, 2 iş, 0 hata) · demo-2 (stopped, 2 iş, 0 hata)
Sonuçlar   : full_success=4 · partial_success=0 · failure=0 · full_success_rate=1.000 · crash_rate=0.000
max G      : p99 4.443 · ortalama 4.236 · en yüksek 4.443
Telemetri  : iş 1 (g42-000000) → 76001 satır · 12 kolon · stride 153 · dönen 497 satır
Sonuç      : BAŞARILI (çıkış 0)
```

**Ek entegrasyon kontrolleri** (geçici betikler, `%TEMP%\ivmex`):

- Worker `telemetry_gzip=True` + `telemetry_mode="all"` → `runs/<batch>/telemetry/*.csv.gz` (4 dosya); `AdminApp.handle("GET", "/api/jobs/1/telemetry")` → 200, `compressed: true`, `total 20`, 20 satır, kolonlar `['t_s','alt_ft','nz']`.
- `telemetry_mode="failed"` (temiz kuyruk, 2 başarılı + 2 başarısız) → yalnız `g4-000001.csv`, `g4-000003.csv` kalır; `first` (`first_n=1`) → tek dosya.
- Gerçek v1 kuyruk artefaktı (`artifacts/w6_queue/queue.sqlite3`) açılışta `w6_queue/2` oldu: 10 done, 0 failed; yeni alanlar `False`; `batches` 2 kayıt. Panel bu kuyrukla başlatıldı: `/api/defaults.def_presets` → `__default__` + `gen0_run … gen4_run` (gen0 varsayılanla aynı `def_hash`, gen1–4 farklı); `/evaluation` → `weighted {probability_mass: 1.0, full_success_rate: 1.0, …}`, `infra_failures: 0`; `/breakdown` → 5 boyut, kovalar (`0–10`, `20–30`, `40+`; `yan`; `≤ MTOW`; `engine`/`none`; `cruise`/`climb`/`takeoff`); `/api/compare` → `deltas {evaluated: −2, full_success_rate: 0.0, max_g_p99: +0.158, avg_max_g: +0.264}`; telemetri 497/76.001.
- Headless Edge ekran görüntüleri: Senaryo Listesi (tanım seçici + bilgi satırı), Değerlendirme (ağırlıklı metrik kartı, altyapı kartı, kırılım tabloları, karşılaştırma seçici), Karşılaştırma sonucu (A/B/Fark tablosu), iş detayı + telemetri grafiği.

### 11.7 W6.1'den sonra kalan açıklar (dürüst)

1. Motor parçası başına yeni `multiprocessing.Pool` (kalıcı işçi havuzu yok) — küçük chunk'ta süreç açma maliyeti sürüyor.
2. Kooperatif iptal parça sınırında etkili (runner çağrısı içinde kesme yok); iptal edilen işin telemetri dosyası `--telemetry-mode all` ise diskte kalabilir.
3. Telemetri hâlâ ham CSV (gzip opsiyonel); otomatik yaş bazlı temizlik `engine.tools purge` ile elle yapılır (parti bazlı).
4. Panel güvenliği: tek paylaşılan token, kullanıcı/rol/audit yok, TLS yok; kuyruk tek makine (yerel SQLite); ileri şema migration aracı yok (yalnız v1→v2 otomatik).
5. Çok büyük partide (>10k iş) `/evaluation` tüm satırları tek JSON'da döner (sunucu tarafı sayfalama yok); kuyruk kuyruğu için adalet/yaşlanma, backoff ve chunk-içi bisect retry yok.
6. CSV/kuyruk biçimleri donmuş JSON şeması değil (kod + rapor sözleşmesi); `scenarios.batch` otomatik faz çiziminde `probability` faz dağılımını içermiyor.
7. W6 dışı: morfoloji geri beslemesi, A5 hız yasası, max G ≤ 3,0 hedefi, Tier-2 toplu doğrulama, LQR/MPC — `plan.md` "KALAN" listesiyle aynı.

## 12. W6.2 (v0.14.0) — ölçek, adalet ve dayanıklılık dalgası

W6.1 sonrası kalan açıkların yazılım tarafı kapatıldı (4 ajan + koordinatör entegrasyonu). Sözleşme şemaları değişmedi.

### 12.1 Kuyruk şeması `w6_queue/3` + denetim kaydı (`engine/store.py`)

- Yeni tablo: `audit(id, at, actor, action, target, detail)` (+ `idx_audit_action`). `w6_queue/1` ve `w6_queue/2` dosyaları açılışta otomatik `w6_queue/3`'e yükseltilir (eksik kolonlar `PRAGMA table_info`, `CREATE TABLE IF NOT EXISTS audit`); bilinmeyen sürüm `ValueError`. Gerçek `artifacts/w6_queue/queue.sqlite3` (v2) açılışta v3 oldu: 10 done korundu.
- Yeni metotlar: `add_audit(actor, action, *, target="", detail="", now=None) -> int`; `list_audit(*, limit=50, action=None)` (en yeni önce `at DESC, id DESC`; `limit < 1` → `ValueError`, `> 500` → 500'e kırpılır); `count_jobs(*, batch_id=None, status=None, outcome=None, search=None) -> int` (`list_jobs` ile aynı süzgeç).
- **Adalet (yaşlanma):** `claim(..., aging_s=3600.0)` → sıralama `(priority + MAX(0, now − created_at) / aging_s) DESC, id ASC`; bekleyen iş her `aging_s` saniyede +1 etkin öncelik kazanır (açlık önlenir); `aging_s <= 0` → eski `priority DESC, id ASC`. `DEFAULT_AGING_S = 3600.0`.

### 12.2 Motor işçisi (`engine/worker.py`)

- **Kalıcı işçi havuzu:** `_PersistentPoolRunner(workers, *, batch_size, timeout_s, pool, entry, mp_context="spawn")` — `runner_jsbsim.runner.plan_batches`/`chunked`/`worker_entry`/`summarize` kullanır; `multiprocessing.get_context("spawn").Pool` ilk `run()`'da BİR kez kurulur, sonraki parçalarda yeniden kullanılır; `get(timeout=…)` zaman aşımı ya da `apply_async`/`entry` istisnası → o dilim `summarize(scenario, "failure", 0.0)` düşürülmüş özet. `run_worker(..., pool_mode="auto")` (CLI `--pool-mode {auto,per_chunk,persistent}`): `auto` → `workers > 1` ise kalıcı havuz, değilse `Tier1Runner` (workers=1 süreç içi seri); enjekte `runner`/`runner_factory` (testler) varsa o kullanılır; çıkışta `close()`.
- **Exponential backoff:** `run_worker(..., retry_max_delay_s=300.0)` (CLI `--retry-max-delay`); iş başına tekrar gecikmesi `min(retry_max_delay_s, retry_delay_s × 2^(attempts−1))` (1 → `retry_delay_s`; `retry_delay_s <= 0` → 0; `retry_max_delay_s <= 0` → sınırsız).
- **Chunk-içi bisect retry:** `run_worker(..., isolate_runner_errors=True)` (CLI `--no-isolate` kapatır). `_run_isolated`: runner istisnası → grup ikiye bölünüp yarılar ayrı denenir (özyineleme); tekil senaryo hatası `errors[sid] = "<Tür>: <mesaj>"` → yalnız o iş `fail(retry=True)`. Zehir senaryo diğer işleri geciktirmez; `isolate_runner_errors=False` eski toplu davranış.
- **İptal edilen işin telemetrisi** her modda (`all` dahil) silinir (`_discard_telemetry`).
- `aging_s` claim'e geçirilir; işçi `info` alanı yeni parametreleri taşır.

### 12.3 Yönetim paneli API (`admin/server.py`)

- `GET /api/batches/<id>/evaluation`: **sayfalı `rows`** — `rows_limit` (varsayılan 500, 1..5000), `rows_offset` (varsayılan 0, ≥0); yeni alanlar `rows_total` (= `counts.total`), `rows_offset`, `rows_limit`, `rows_truncated` (`rows_offset + len(rows) < rows_total`). W6.3 döneminde `metrics`, `weighted`, `outcomes`, `infra_failures`, `top_failure_reasons`, `max_g`, `breakdown` TÜM işler üzerinden hesaplanıyordu; **W12.6 (A3) düzeltmesi:** değerlendirme sayaç/oran/`max_g`/`weighted`/`metrics` ve `breakdown` kovaları yalnız `status='done' AND COALESCE(infra_failure,0)=0` işleri kapsar (`metrics.evaluate` paydası; `infra_failure=1` uçuş sonucu sayılmaz); `infra_failures` sayacı, `counts.done` ve `rows` tüm işlerdir (aşağıdaki W6.3 anlatımı bu noktada tarihseldir). `EVALUATION_MAX_ROWS = 250 000` sınırı W6.3'te kaldırıldı.
- YENİ `GET /api/batches/<id>/jobs?status=&outcome=&search=&limit=&offset=&order=asc|desc` → `{"batch_id", "jobs", "total", "limit", "offset", "order"}`; `limit` 1..2000 (varsayılan 200), `order` yalnız `asc|desc`, geçersiz enum/limit → 400, parti yok → 404. Sunucu taraflı filtreleme + sayfalama (`store.list_jobs` + `store.count_jobs`).
- `GET /api/jobs` yanıtına `"total"` (filtreye uyan toplam) eklendi.
- **Denetim kaydı:** mutasyon uçları `store.add_audit` çağırır — `batch.generate`, `batch.import`, `batch.retry-failed`, `batch.cancel`, `batch.delete`, `job.retry`, `job.cancel`, `queue.retry-failed`; aktör `X-Admin-Actor` başlığı (kırpılmış, ≤60 karakter) ya da `"admin"`; `target` batch_id / `iş #<id>` / `"-"`. YENİ `GET /api/audit?limit=` (varsayılan 50, 1..500) → `{"entries": [...]}`; `GET /api/state` → `"audit"` (son 10, en yeni önce).
- Testler: `tests/test_admin_server.py` 19 → 29 (+10 yeni test).

### 12.4 Panel arayüzü (`admin/assets.py`)

- Değerlendirme tablosu **sunucu taraflı** filtre + sayfalama: `EVAL_PAGE = {offset, limit: 100, total}`, `EVAL_FILTERS = {status, outcome, search}`; `loadEvalRows()` → `/api/batches/<id>/jobs?...&limit=100&offset=…&order=asc`; `#e-rowcount` "başlangıç–bitiş / toplam iş"; sayfalama çubuğu `◀ Önceki` (`#e-prev`), `#e-page-info` ("Sayfa 2 / 2"), `Sonraki ▶` (`#e-next`); filtre değişimleri offset'i sıfırlar, arama 250 ms debounce; batch değişince offset 0; otomatik yenilemede offset korunur; `renderEval` artık tabloyu çizmez (`EVAL_DATA.rows` kullanılmaz). Kartlar/kırılım/karşılaştırma/karşılaştırma seçici aynen.
- Panel'e **"Son işlemler"** kartı (`#audit-table`): `STATE.audit` → Zaman | Aktör | İşlem (rozet) | Hedef | Ayrıntı.
- Kuyruk sekmesi `res.total` gösterir (`"x / total iş gösteriliyor"`).

### 12.5 Senaryo partisi + araçlar (`scenarios/batch.py`, `engine/tools.py`)

- **`probability` otomatik faz ağırlığı:** `onset_phases=None` iken çizilen faz için `P(faz | tür) = phase_weights(ftype)[ONSET_PHASES.index(faz)] / Σ` çarpıma eklenir (tam çarpım ve ağırlıklı mod). Açık `onset_phases` listesinde davranış aynı (w_phase). Varsayılan eksenler: `none` satırı 1/1500; `engine` satırı `(1/1500)·P(faz)` (ör. cruise için 0,25 → 1/6000); partinin toplamı **0,4128** (seed 42) — her hücreye tek faz çekildiği için beklenen katkı Σ P²; açık faz listesiyle tam çarpımda toplam 1. Ağırlıklı metrikler orana dayanır (Σp·X/Σp), bu durumdan etkilenmez.
- **CSV formül enjeksiyonu kaçışı:** `label`/`notes` `=`, `+`, `-`, `@`, `\t`, `\r` ile başlıyorsa dışa aktarımda başa `'` eklenir; içe aktarımda simetrik çözülür (roundtrip birebir).
- **`python -m engine.tools prune-telemetry --runs-root DIR [--older-than-days 7] [--dry-run | --yes]`:** `runs_root/*/telemetry/` altındaki `.csv`/`.csv.gz` dosyalarından `mtime <= now − gün×86400` olanları siler (dry-run varsayılan; `--dry-run`/`--yes` ikisinden biri zorunlu); `runs_root.resolve()` altı güvenlik kontrolü; özet "N aday · X MB".

### 12.6 Testler ve kanıtlar

| Dosya | W6.1 | W6.2 | Yeni kapsam |
|-------|------|------|-------------|
| `tests/test_queue_store.py` | 18 | **23** | v1→v3 ve v2→v3 migration, audit ekle/listele/limit, `count_jobs`, yaşlanan claim (yaşlı düşük öncelik yenisini geçer; `aging_s<=0`; eşitlikte id) |
| `tests/test_engine_worker.py` | 20 | **36** | backoff (5→10 sn, tavan), bisect izolasyonu (poison senaryo; `--no-isolate`), iptal telemetrisi (runner öncesi/sonrası, `all`), `_PersistentPoolRunner` (tek havuz iki `run`, `close`, timeout/istisna → düşürülmüş özet), `pool_mode` |
| `tests/test_admin_server.py` | 19 | **29** | evaluation sayfalama (`rows_limit/rows_offset/rows_total/rows_truncated`), `/api/batches/<id>/jobs` (filtre/sıra/limit/total/404/400), `/api/jobs.total`, audit (aktör başlığı, tüm işlem adları, state.audit, limit, kalıcılık, token) |
| `tests/test_admin_evaluation.py` | 15 | 15 | değişmedi |
| `tests/test_scenario_batch.py` | 11 | **13** | `probability` faz ağırlığı (factorial + weighted + açık faz), CSV formül kaçışı roundtrip |
| `tests/test_engine_tools.py` | 10 | **12** | `prune-telemetry` (aday/dry-run/silme, `summary.json` dokunulmaz, CLI bayrakları) |
| `tests/test_w6_e2e.py` | 3 | **4** | sayfalı evaluation + `/api/batches/<id>/jobs` + audit + `pool_mode` (iki worker + HTTP) |
| **Toplam** | **393** | **429** | `ruff check .` temiz |

**Gerçek uçuşlu W6.2 demosu — kalıcı havuz** (`python scripts/w6_demo.py --flights 4 --engines 1 --workers-per-engine 2 --chunk 2 --pool-mode persistent --telemetry-mode all --queue artifacts/w6_demo_run2/queue.sqlite3 --runs-dir artifacts/w6_demo_run2/runs`):

```
Motorlar   : 1 süreç · chunk=2 · workers/motor=2 · telemetri=all · havuz=persistent
Kuyruk     : toplam 4 · done 4 · failed 0 · pending 0 · running 0 · canceled 0
İşçiler    : demo-1 (stopped, 4 iş, 0 hata)   → motor log: parça #1: 2 iş · 13.1 sn · parça #2: 2 iş · 8.3 sn
Sonuçlar   : full_success=4 · partial_success=0 · failure=0 · full_success_rate=1.000 · crash_rate=0.000
max G      : p99 4.443 · ortalama 4.236 · en yüksek 4.443
Telemetri  : iş 1 (g42-000000) → 76001 satır · 12 kolon · stride 153 · dönen 497 satır
Motorlar   : çıkış kodları [0] · Sonuç: BAŞARILI (çıkış 0)
```

Aynı komut `--pool-mode per_chunk` ile (`artifacts/w6_demo_run3`, `--telemetry-mode none`): parça #1 8,7 sn, parça #2 **11,8 sn** (yeni Pool + alt süreçlerde JSBSim yeniden içe aktarımı; persistent'ta parça #2 8,3 sn). Tek örneklem — yönü gösterir, istatistiksel iddia değildir.

**Diğer doğrulamalar:** gerçek `artifacts/w6_queue` kuyruğu v2→v3 migrate edildi (10 done, audit 0). Panel bu kuyrukla başlatıldı; API ile 120 işlik "Pager demosu" partisi (`enqueue=false` → 120 canceled; `retry-failed` → 120; `cancel` → 120) ve 1 işlik "Audit demo" partisi oluşturuldu: kuyruk 131 iş (10 done + 121 canceled), audit kayıtları `batch.generate` (aktör `demo-ajan`, X-Admin-Actor), `batch.retry-failed` (120 iş), `batch.cancel` (120 iş), `batch.generate` (admin) olarak yazıldı. Headless Edge ekran görüntüleri: Panel (şema `w6_queue/3`, "Son işlemler" kartı 4 kayıt), Değerlendirme sayfa 1 (`#e-rowcount` "1–100 / 120 iş", sayfa çubuğu), proxy ile `#e-next` tıklanınca sayfa 2 ("101–120 / 120 iş", satırlar 111–130), Kuyruk (`#q-count` "131 / 131 iş gösteriliyor" beklenir). 120 işlik partide kırılım kovaları (`n` sayıları) ve "Bekleyen/koşan 0/0" doğru; tüm işler iptal olduğundan tam başarı oranları "—".

### 12.7 W6.2'den sonra kalan açıklar (W6.3 sonrası güncel durum: §13.7)

1. Kooperatif iptal parça sınırında etkili (runner çağrısı içinde kesme yok).
2. Telemetri ham CSV (gzip opsiyonel); yaş bazlı temizlik `engine.tools prune-telemetry` / `purge` ile elle yapılır (otomatik zamanlanmış politikası yok).
3. Panel güvenliği: tek paylaşılan token, kullanıcı/rol yok (denetim kaydı aktörü `X-Admin-Actor` başlığından gelir — kimlik doğrulaması değildir), TLS yok; kuyruk tek makine (yerel SQLite) içindir; ileri şema migration aracı yok (v1/v2→v3 otomatik).
4. Değerlendirme agregatları `EVALUATION_MAX_ROWS = 250 000` satırla sınırlı; `rows` sayfalanır ama kartlar/kırılım için tüm satırlar belleğe alınır.
5. `probability`: otomatik faz çiziminde parti toplamı 1'den küçük (üretim modeli olasılığı; Σ P²); ağırlıklı örneklemin toplamı örneklem başına 1 civarında salınır; ağırlıklı metrikler orana dayanır.
6. CSV/kuyruk biçimleri donmuş JSON şeması değil (kod + rapor sözleşmesi).
7. W6 dışı: morfoloji geri beslemesi, A5 hız yasası, max G ≤ 3,0 hedefi, Tier-2 toplu doğrulama, LQR/MPC — `plan.md` "KALAN" listesiyle aynı.

## 13. W6.3 (v0.15.0) — güvenlik, parça-içi iptal, SQL agregasyonu ve sözleşme terfii

W6.2 sonrası kalan açıkların (rapor §12.7 madde 1–6) yazılım tarafı kapatıldı. Dalga düzeni: 1. dalga **B1** (engine/runner), **B2** (admin auth/TLS/UI), **B4** (contracts); 2. dalga **B3** (admin server SQL entegrasyonu); koordinatör: `scripts/w63_demo.py`, e2e testi, `admin/server.py` küçük optimizasyon (senaryo haritası yalnız `done` özeti varsa), entegrasyon, doküman/sürüm/push. Çekirdek 7 sözleşme şeması değişmedi; kuyruk şeması `w6_queue/3` kaldı.

### 13.1 Panel kimlik doğrulama, roller ve TLS (`admin/auth.py` yeni + `admin/server.py` + `admin/assets.py`)

- **`admin/auth.py` (yalnız stdlib):** kullanıcı dosyası JSON — `{"version": 1, "session_secret": "<64 hex>", "users": [{"username", "role", "salt", "hash", "iterations", "created_at"}]}`; yazma atomik (tmp + `os.replace`). Parola özeti PBKDF2-HMAC-SHA256 (`salt = token_hex(16)`, varsayılan 200 000 iterasyon, kullanıcı kaydında saklanır), doğrulama `hmac.compare_digest`; kullanıcı yokken de sahte PBKDF2 koşar. Kullanıcı adı `[A-Za-z0-9_.-]{1,40}`, parola ≥ 6 karakter, roller `ROLES = ("admin", "operator", "viewer")`; bozuk dosya açık `ValueError`.
- **API:** `load_users_file`, `save_users_file`, `add_user(path, username, password, role, *, iterations=200_000, now=None)` (kullanıcı varsa `ValueError`), `remove_user`, `set_user_role`, `list_users` (hash/salt döndürmez), `verify_credentials(path, username, password) -> rol | None`, `make_session_cookie(secret_hex, username, role, *, hours=12.0, now=None)` (`base64url(JSON {"u","r","exp"}) + "." + base64url(HMAC-SHA256)`; stateless), `read_session_cookie`, `cookie_header(name, value, *, max_age_s, secure=False)`, `get_cookie`, `role_allows(role, need)`, `ROLE_ORDER`, `SESSION_COOKIE = "evo_admin_session"`.
- **CLI:** `python -m admin.auth add-user --file PATH --user NAME --role {admin,operator,viewer} [--password PW] [--iterations N]` (parola verilmezse `getpass` iki kez), `list-users --file PATH`, `remove-user`, `set-role`; çıkış kodları 0/2 (`Hata: ...`).
- **`AdminApp(..., users_file=None, session_hours=12.0)`: auth modları** — `users` (users_file var; `--token` da verilmişse token kabul edilir, rol `admin`, audit aktörü `"token"`), `token` (eski `X-Admin-Token` / `?token=`), `open` (varsayılan localhost). `open`/`token` modlarında mevcut davranış ve `X-Admin-Actor` aynen korunur. `users_file` yok/bozuksa `AdminApp` açılışta hata verir.
- **Uçlar:** `POST /api/login` (`{"username","password"}` → 200 `{ok, username, role}` + `Set-Cookie: evo_admin_session=...; HttpOnly; SameSite=Strict; Path=/; Max-Age=<session_hours·3600>` (+`Secure` yalnız TLS açıkken); hatalı → 401 `{"error": "kullanıcı adı veya parola hatalı"}`; audit `auth.login`), `POST /api/logout` (200 + `Max-Age=0`; audit `auth.logout`), `GET /api/me` → `{auth_mode, username, role, can_write, can_delete, can_admin}`. `users` modunda herkese açık uçlar: `GET /`, `GET /api/health`, `POST /api/login`, `POST /api/logout`; diğer tüm uçlar kimliksiz 401 `{"error", "auth_required": true}`.
- **Roller (`_ROLE_POLICY` tek tablo):** `viewer` → tüm GET'ler (+ CSV/telemetri indirme); `operator` → GET + generate/import/estimate/csv-export/batch retry-failed/cancel/job retry/cancel/queue retry-failed; `POST /api/batches/<id>/delete` → **403** ("bu işlem için admin rolü gerekli"); `admin` → hepsi. `users` modunda `X-Admin-Actor` başlığı **yok sayılır** (audit aktörü oturum kullanıcısı); 403'ler ve sahte başlık audit'e yazılmaz.
- **TLS:** `create_server(app, host, port, *, verbose=False, ssl_certfile=None, ssl_keyfile=None)` — ikisi birlikte verilirse `SSLContext(PROTOCOL_TLS_SERVER)`, `minimum_version = TLSv1_2`, `load_cert_chain`, `wrap_socket`; `app.ssl_enabled = True` (çerez `Secure`). Yalnız biri → `ValueError("TLS için --ssl-cert ve --ssl-key birlikte verilmeli")`. `X-Forwarded-Proto`'ya güvenilmez. CLI: `--users-file`, `--session-hours 12`, `--ssl-cert`, `--ssl-key`; başlangıç çıktısı auth modu + `https://` URL.
- **UI (`admin/assets.py`):** açılışta `GET /api/me`; 401 + `auth_required` → tam ekran `#login-overlay` (`#login-user`, `#login-pass` type=password, `#login-btn`, `#login-err`; Enter ile submit). Başarılı giriş → `ME` saklanır, `loadDefaults` + `refreshState` + sekme akışı (`afterAuth`). 401 dönen herhangi bir çağrıda `requireLogin()` giriş katmanını yeniden açar; `ME` yokken otomatik yenileme istek atmaz. Header: `#who` ("admin-user · admin" / "token" / "açık mod") + `#btn-logout` ("Çıkış", yalnız users modunda; `POST /api/logout` → reload). Rol duyarlılığı: `can_write=false` → `#b-generate`, `#u-submit`, `#e-retry`, `#e-cancel`, `#q-retry-all`, `#b-export` gizli+disabled, `#ro-note` "salt-okunur rol" bilgisi; `can_delete=false` → `#e-delete` ("Partiyi sil") gizli; satır içi iş butonları `canWrite()` ile çizilir. `users` modunda HTML'e paylaşılan token gömülmez (`var TOKEN = ""`).

### 13.2 Parça-içi kooperatif iptal (`runner_jsbsim/runner.py`, `engine/worker.py`)

- `worker_entry(batch, aircraft_xml_path, autopilot_def, telemetry_dir=None, use_twin_commands=False, cruise_speedup=1.0, cancel_dir: Path | None = None)`: her senaryodan **ÖNCE** `<cancel_dir>/<safe_name(scenario_id)>.cancel` dosyası varsa senaryo atlanır (uçuş yok, telemetri yok, özet yok; dönen listede yer almaz). `_cancel_name` kuralı `engine.worker.safe_name` ile birebir (regex `[^A-Za-z0-9_.-]+` → `_`, baş/son `._` kırp, boşsa `"x"`, en çok 120). `Tier1Runner.run(..., cancel_dir=None)` sıralı yolda keyword, havuz yolunda 7. konumsal argüman olarak iletir; `run` dönüşünde özeti olmayan senaryolar filtrelenir.
- `run_worker(..., cancel_poll_s=1.0)` (CLI `--cancel-poll S`; `<= 0` → parça-içi gözcü kapalı, iptal runner dönünce uygulanır): `_process_group` `runs/<batch>/cancel` dizinini kurar; **iptal gözcüsü thread'i** (`_worker_cancel_watch`, daemon, kendi `QueueStore(path, timeout_s=2.0)` bağlantısı, `interval_s=cancel_poll_s`) aktif işler için `is_cancel_requested` sorar ve istenmişse marker'ı atomik yazar (tmp + `os.replace`). `cancel_dir` runner'a yalnız `run` imzası `cancel_dir` parametresi ya da `**kwargs` kabul ediyorsa geçirilir; parça bitince dizin + içeriği temizlenir. Atlanan senaryonun özeti dönmediği için mevcut akış (`is_cancel_requested` kontrolü `summary is None`'dan önce) işi `cancel_running` ile `canceled` yapar ve telemetrisini siler.
- Etki: iptal, parçanın sonunu beklemeden **uçuşlar arasında** etkili olur (tek sıralı `worker_entry` döngüsünde ya da havuz işçisinin alt diliminde bir sonraki senaryoya geçmeden). Tek bir uçuşun (`run_flight`) ortasında kesme yoktur.

### 13.3 Otomatik telemetri yaş politikası (`engine/worker.py`)

- `run_worker(..., telemetry_retention_days=0.0, telemetry_retention_interval_s=3600.0)`; CLI `--telemetry-retention-days N` (0 = kapalı), `--telemetry-retention-interval S` (≤ 0 → yalnız başlangıçta bir kez). `days > 0` iken worker başlarken bir kez ve boş döngüde `clock()` ile aralık doldukça `engine.tools.prune_telemetry(runs_root, older_than_days=days, dry_run=False, now=clock())` çağrılır; silinen dosya varsa `[<worker_id>] telemetri saklama: N dosya silindi · X MB` basılır; hata worker'ı düşürmez (yutulur). `info` alanına parametreler eklenir.

### 13.4 SQL tarafı değerlendirme agregasyonu — 250k satır sınırı kalktı (`engine/store.py`, `admin/server.py`)

- `QueueStore.evaluation_aggregates(batch_id)` → `counts`, `outcomes` (`status='done' AND COALESCE(infra_failure,0)=0`; W12.6 A3 — önceki W6.3 anlatımı yalnız `done` idi), `infra_failures` (`done` + `infra_failure=1`), `done` (infra dâhil tüm `done`), `crash` (failure + failure_reasons içinde `"crash"`, `json_each`; infra hariç), `tailstrikes` (`summary_json.tailstrike = true`; infra hariç), `max_g` (`min, max, mean, p99, count`; p99 = sıralı `max_g` üzerinde `min(ceil(0.99·(n−1)), n−1)` indeksi — `metrics.engine._percentile` ile aynı; infra hariç), `probability_mass_done` (infra hariç), `probability_mass_all` (tüm işler), `weighted` (`success, partial, failure, max_g_sum, max_g_mass`; infra hariç). JSON1 (`json_extract`/`json_each`, `json_valid`/`json_type` korumalı) + GROUP BY/SUM; parti yoksa `None`.
- `QueueStore.breakdown_aggregates(batch_id, *, mtow_kg=12000.0)` → 5 boyut (sabit sıra: hız, yön, kütle, arıza türü, başlangıç fazı); kova anahtarları/sıralaması `admin/evaluation.py` sabitleriyle birebir (hız aralıkları `[0,10)… ≥40`, yön `deg % 360` ile baş ≤45 / ≥315, yan <135 veya >225, kuyruk; kütle `≤ MTOW` / `> MTOW (aşırı yük)`; arıza türü/faz `(-n, key)`); her kova: `key, n, evaluated, full_success, partial_success, failure, max_g_sum, max_g_count, probability_sum, weighted_done_mass, weighted_success`; `n` ve `probability_sum` kovadaki tüm işler, `evaluated`/outcome/`max_g`/ağırlıklı toplamlar `status='done' AND COALESCE(infra_failure,0)=0` işler (W12.6 A3); boş kovalar listelenmez; sayısal olmayan/NULL değerler o boyutta kovaya yazılmaz.
- `QueueStore.done_summaries(batch_id)` (id ASC; yalnız `status='done' AND COALESCE(infra_failure,0)=0` + geçerli nesne `summary_json`; W12.6 A3), `QueueStore.scenario_map(batch_id)` (`scenario_id → scenario`, tüm işler; RCA bağlamı), `QueueStore.failure_reason_counts(batch_id, *, limit=20)` (`json_each`; bozuk/dizi olmayan JSON ve dizi/nesne öğeleri atlanır; skalerler `str(reason)` karşılığı; sıra: sayı azalan, eşitlikte ilk görülme `MIN(id·1_000_000 + öğe sırası)`; `limit < 1` → `[]`).
- `_compute_evaluation`: tek bağlantıda `get_batch` (404), `evaluation_aggregates`, `done_summaries` (infra hariç geçerli `done` özetleri), (yalnız `summaries` doluysa) `scenario_map`, `list_jobs(batch_id, limit=rows_limit, offset=rows_offset, order="asc")`, `failure_reason_counts(limit=20)`. Yanıt şeması **aynen**: `schema, batch, counts, evaluated, ready, metrics, weighted, infra_failures, outcomes, top_failure_reasons, max_g{min, mean, max}, rows, rows_total, rows_offset, rows_limit, rows_truncated`. `weighted` SQL toplamlarından kurulur (`mass = success+partial+failure`; oranlar `mass>0` ise; `avg_max_g = max_g_sum/max_g_mass`; `unweighted_full_success_rate` özetlerden; W12.6: infra_failure=1 işler `outcomes`/`weighted`/`max_g`/`metrics`'ten dışarıda, `infra_failures`/`counts.done`/`rows` tüm işlerde). `EVALUATION_MAX_ROWS` ve `_done_probabilities` kaldırıldı → `rows` sayfalaması offset sınırı olmadan tüm partiyi kapsar; `rows_offset` toplamın ötesinde `rows=[]`, `rows_truncated=false`.
- `_api_breakdown`: `breakdown_aggregates` → eski 10 alanlı kova yanıtı (`label` `DIMENSIONS`'tan; ham toplamlar yanıta konmaz; `full_success_rate`, `avg_max_g`, `weighted_full_success_rate` türetilir).
- `_api_compare`: iki `_compute_evaluation(..., rows_limit=1)` çağrısı; yanıt `compare_evaluations` ile aynı (gereksiz satır sayfası çekilmez).
- **Ölçüm (30 000 işlik sentetik parti, `scripts/w63_demo.py`):** `/evaluation?rows_limit=5` **≈334 ms** (üretim 4,3 sn), son sayfa `rows_offset=29995` 5 satır + `rows_truncated=false`; `/breakdown` **≈1 358 ms** (5 boyut × GROUP BY, 30k satır; ikinci ölçüm). İlk sürümde senaryo haritası done özeti olmasa da okunuyordu (758 ms); koordinatör `scenarios = store.scenario_map(batch_id) if summaries else {}` ile 334 ms'e indirdi.

### 13.5 İki yeni sözleşme (B4)

- `contracts/schemas/batch_row.schema.json` (x-version 1.0.0) + `contracts/examples/batch_row.example.json` — CSV satırının düz metin sözlüğü: **18 zorunlu kolon** (hepsi string, `CSV_COLUMNS` ile birebir), `additionalProperties: false`, sayı-metni/enum pattern'leri (`wind_shear_enabled` `0|1|boş`, `failure_type` enum vb.); üretici A3, tüketici A1/A10.
- `contracts/schemas/queue_job.schema.json` (x-version 1.0.0) + `contracts/examples/queue_job.example.json` — kuyruk işi görünümü: **24 zorunlu çekirdek alan** (`scenario_brief` içinde 9 zorunlu alt alan), `get_job` için 5 isteğe bağlı alan (`scenario_hash, def_hash, scenario, summary, run_dir`), üst düzey `additionalProperties: true`; `status` `JOB_STATUSES`, `outcome` `JOB_OUTCOMES + null`.
- `tests/test_contracts.py` `EXPECTED_STEMS` 7 → **9** ("9 sözleşme: 7 çekirdek + 2 W6 yardımcı biçimi"; 18 → 22 test); `contracts/README.md` tablo + sürüm geçmişi. Çekirdek 7 şemanın içeriği/sürümü değişmedi. Yeni `tests/test_w63_contracts.py` (13 test) gerçek üretici çıktılarıyla doğrular: `generate_batch` (1500 varsayılanın tamamı, özel eksen + formül kaçışlı `label`/`notes` + kanonik olmayan `phases_json` + boş `probability`/`payload_margin_kg`), `rows_to_csv → parse_csv → row_to_csv_dict` turu, `QueueStore` pending/running/done/canceled/failed/infra_failure/reused durumları ve örnek tazeliği.

### 13.6 Testler, demo ve diğer kanıtlar

| Dosya | W6.2 | W6.3 | Yeni kapsam |
|-------|------|------|-------------|
| `tests/test_admin_auth.py` | — | **20** (yeni) | `admin.auth` birimleri (PBKDF2 doğru/yanlış, rol/kullanıcı adı/parola doğrulama, ekle/sil/rol değiştir, `list_users` hash sızdırmaz, kalıcılık, bozuk dosya, çerez geçerli/kurcalanmış/yanlış secret/süresi dolmuş, `role_allows`, CLI add/list/remove/set-role); HTTP: users modu 401/`auth_required`, yanlış parola 401, giriş + `Set-Cookie` (`HttpOnly`, `SameSite=Strict`, `Path=/`), `/api/me`, roller (viewer GET 200 / yazma 403, operator generate 200 + audit aktörü kullanıcı adı + delete 403, admin delete 200), token+users (audit aktörü `"token"`), açık mod eski davranış, `create_server` TLS parametre doğrulaması, `--help` |
| `tests/test_admin_sql_eval.py` | — | **11** (yeni) | evaluation paritesi (eski satır-tabanlı referans: counts/outcomes/infra_failures/evaluated/metrics/weighted/top_failure_reasons/max_g/rows), sayfalama (4+4+1, offset sınırları, 400'ler), `list_jobs` spy (evaluation yalnız `limit ≤ 3`, breakdown hiç çağırmıyor), 3000 işlik büyük parti (ilk/son sayfa), boş/bilinmeyen parti, top_failure_reasons 20 cap + eşitlik sırası, kütle 0 weighted, invalid outcome metrics hata gövdesi, breakdown paritesi + kova sınır değerleri + boş parti, compare paritesi + 400/404 |
| `tests/test_queue_store.py` | 23 | **31** | B1 (+5): `evaluation_aggregates` (elle hesaplanan sayımlar, crash/tailstrike/infra, p99 `_percentile` çaprazı, weighted), `breakdown_aggregates` (kova sınırları: 10→"10–20", 40→"40+", 45→baş, 135→kuyruk, 270→yan, 12000→"≤ MTOW", 12000.5→"> MTOW"), `done_summaries`, `scenario_map`, boş/bilinmeyen parti; B3 (+3): `failure_reason_counts` (çoklu/tekrar/eşitlik, limit 20 cap ve `limit<=0`, bozuk/dizi olmayan JSON) |
| `tests/test_engine_worker.py` | 36 | **45** | B1 (+9): otomatik telemetri saklama (başlangıçta eski silinir/yeni kalır, aralık dolunca ikinci tarama, `days=0` dokunmaz, CLI bayrakları), parça-içi iptal gözcüsü (marker yazımı, iptal edilen iş `canceled`, diğerleri `done`, `cancel_dir` temizliği, `cancel_poll_s=0` → `cancel_dir` geçilmez, `cancel_dir` kabul etmeyen runner) |
| `tests/test_runner_cancel.py` | — | **5** (yeni) | `worker_entry` `cancel_dir` (JSBSim monkeypatch; işaretli senaryo uçuş/telemetri/özet üretmeden atlanır; `run_flight` çağrı sayısı), `_cancel_name` Windows-güvenli eşleme, `Tier1Runner.run` iletimi |
| `tests/test_contracts.py` | 18 | **22** | `EXPECTED_STEMS` 9 (7 çekirdek + `batch_row`, `queue_job`) |
| `tests/test_w63_contracts.py` | — | **13** (yeni) | gerçek üretici → `batch_row` / `queue_job` şema doğrulaması |
| `tests/test_w6_e2e.py` | 4 | **5** | W6.3 e2e: users modu (admin/operator/viewer), oturumsuz 401, yanlış parola 401, `HttpOnly; SameSite=Strict`, sahte `X-Admin-Actor` yok sayılır (audit aktörü `e2e-admin`), viewer yazma 403, operator silme 403, iki worker + SQL agregasyonlu sayfalı değerlendirme (4+4+1), `/api/batches/<id>/jobs` filtre, `/breakdown`, `/api/audit`, `/api/state` |
| **Toplam** | **429** | **500** | +71; `ruff check .` temiz; değişmeyen dosyalar: admin_server 29, admin_evaluation 15, scenario_batch 13, engine_tools 12, flight_wiring 10, … |

**Gerçek uçuşlu W6.3 demosu** (`python scripts/w63_demo.py --flights 4 --big-batch 30000 --queue artifacts/w63_demo_run2/queue.sqlite3 --runs-dir artifacts/w63_demo_run2/runs`) → **BAŞARILI** (çıkış 0):

```
Panel      : auth=users · kullanıcı dosyası artifacts/w63_demo_run2/users.json
Kimlik     : oturumsuz /api/state→401 · yanlış parola→401 · admin giriş→200 (HttpOnly=True, SameSite=Strict=True)
             viewer GET→200 / POST→403 · auth_ok=True
Parti      : b20261222-064954-dd51 · 4 senaryo · chunk=4 · iptal hedefi iş #4 (sıra 3)
İptal      : HTTP 200 → cancel_requested · son durum canceled · iptal telemetrisi→HTTP 404 · cancel dizini temiz=True
Sonuçlar   : done 3 · canceled 1 · failed 0 · pending 0 · running 0 · değerlendirilen 3 · outcomes {"full_success": 3, "partial_success": 0, "failure": 0}
Telemetri  : tamamlanan iş #1 → HTTP 200 · 76001 satır (dönen 497) · iptal edilen iş → HTTP 404
Saklama    : 1 gün · eski dosya silindi=True · log: [w63-demo] telemetri saklama: 1 dosya silindi · 0.002 MB
Denetim    : 4 kayıt · batch.generate(admin-user)=True · job.cancel(admin-user)=True · viewer girişi=True · sahte aktör yok=True
Büyük parti: b20261222-065018-b401 · 30000 iş · üretim 4.30 sn · /evaluation?rows_limit=5 → 333.8 ms · satır 5/30000 (truncated=True) · son sayfa 5 satır (truncated=False) · /breakdown 1358.2 ms · big_ok=True
Motor      : çıkış kodu 0
Sonuç      : BAŞARILI
```

- Worker logu (gerçek JSBSim v1.3.3, tek motor `--workers 1 --chunk 4 --cancel-poll 0.5 --telemetry-mode all`): `[w63-demo] telemetri saklama: 1 dosya silindi · 0.002 MB` → `[w63-demo] parti b20261222-064954-dd51: 4 iş → 3 tamam, 1 iptal, 0 hata·tekrar (23.3 sn)` → `parça #1: 4 iş · 23.3 sn`. Telemetri dizininde yalnız 3 `done` senaryonun dosyaları var (`g42-000000..2`); iptal edilen `g42-000003` için dosya yok; `runs/<batch>/cancel` dizini silinmiş; `eski_parti/telemetry/` boş.
- Denetim (4 kayıt, en yeni önce): `auth.login(viewer-user)`, `job.cancel(admin-user, iş #4, cancel_requested)`, `batch.generate(admin-user, b…-dd51)`, `auth.login(admin-user)`.
- Büyük parti: 30 000 iş (12 hız × 10 yön × 6 kütle × 5 CG × 10 arıza varyantı; `enqueue=false` → 30 000 canceled) 4,30 sn'de üretildi; `/evaluation?rows_limit=5` 333,8 ms (satır 5/30000, `truncated=true`), `/evaluation?rows_limit=5&rows_offset=29995` son sayfa 5 satır (`truncated=false`); `/breakdown` 1 358,2 ms (5 boyut: hız 5, yön 3, kütle 2, arıza türü 4, faz 5 kova).
- Panel (headless Edge, users modu): giriş katmanı (`#login-overlay`: "KOVAN 2.0 — Yönetim Paneli / Bu panel için oturum açın. / Kullanıcı adı / Parola / Giriş yap"; header "giriş gerekli"); proxy ile `admin-user` girişi sonrası Dashboard (`#who` "admin-user · admin" + "Çıkış"; "Son işlemler" kartında 6 audit satırı; iki parti: 30 000 işlik büyük parti ve 4 senaryoluk gerçek uçuş 100,0%) ve Değerlendirme sekmesi (`3 / 4 değerlendirilen`, %100 tam başarı, max G p99 4.44, iş #4 `iptal — hata: kullanıcı isteğiyle iptal edildi`, kırılım tabloları, `1–4 / 4 iş`, "Partiyi sil" admin rolünde etkin).
- Not: ilk demo koşusu (`artifacts/w63_demo_run1`, senaryo haritası optimizasyonu öncesi) da BAŞARILI idi; evaluation 758,1 ms / breakdown 2 531,5 ms ölçüldü. Koordinatör optimizasyonundan sonraki `run2` sayıları yukarıdadır.

### 13.7 W6.3'ten sonra kalan açıklar (W7 sonrası güncel durum: §14.7)

1. **İptal uçuş içinde kesmez:** kooperatif iptal uçuşlar arasında etkilidir; tek bir `run_flight` çağrısının ortasında durdurma yoktur. Havuz kipinde (`workers > 1`) marker ancak ilgili alt süreç yeni senaryoya geçerken okunur; alt dilimde başlamış uçuş biter (özet yine yazılmaz, iş `canceled` olur).
2. **Stateless oturum:** `POST /api/logout` yalnız çerezi siler (`Max-Age=0`); ele geçirilmiş eski imzalı çerez `session_hours` (varsayılan 12) dolana kadar geçerlidir. Sunucu tarafı oturum iptal listesi yoktur.
3. **TLS sertifika yönetimi yok:** `--ssl-cert/--ssl-key` verilirse TLS 1.2+ bağlam kurulur; sertifika üretimi/yenileme operatörün işidir. `Secure` çerezi yalnız `ssl_enabled` iken eklenir (`X-Forwarded-Proto`'ya güvenilmez).
4. **SQL agregatları dejenere satırlarda eski satır-tabanlı hesaptan sapabilir:** negatif olasılık toplama katılır, aynı `scenario_id`'li kopya satırlar ayrı sayılır, `jobs.outcome` sütunu kullanılır (eski hesap p'yi 0'a kırpar, senaryo kimliğiyle tek değere indirger, özetin outcome'unu kullanırdı); breakdown SQL kovaları bool/negatif olasılık ve metin dışı arıza türü/fazında SQL tip kurallarıyla işler; `failure_reason_counts` dizi/nesne öğelerini saymaz (skalerleri `str()` karşılığına çevirir). Normal `complete()` işlerinde parite testi birebir.
5. **Bellek/CPU:** `GET /evaluation` hâlâ `done` özetlerini (metrik için) ve (done varsa) tüm senaryo haritasını (RCA bağlamı) belleğe çözer; yalnız `rows` ve toplamlar SQL'dendir. 30k işte ≈0,33 sn (evaluation), ≈1,36 sn (breakdown); daha büyük partide senaryo haritası çözümü doğrusal büyür. Breakdown her istekte 5 `GROUP BY` sorgusu koşar (önbellek yok).
6. **Kullanıcı dosyası:** tek JSON dosyası; eşzamanlı `add_user` yarışına karşı dosya kilidi yok (yazma atomik tmp+replace, son yazan kazanır); parola politikası yalnız ≥ 6 karakter (karmaşıklık/2FA yok); `admin.auth add-user --password` parolayı komut satırında alabilir (geçmişe düşer; önerilen `getpass`).
7. **Kuyruk/dağıtım:** kuyruk tek makine (yerel SQLite); ileri şema migration aracı yok (v1/v2→v3 otomatik); auth yalnız panel HTTP katmanındadır — motor işçisi kuyruk dosyasına doğrudan erişir; çok makine dağıtımı yok.
8. **W6 dışı kalanlar:** morfoloji geri beslemesi, A5 hız yasası, max G ≤ 3,0 hedefi, Tier-2 toplu doğrulama, LQR/MPC; telemetri arşivleme (yaş temizliği worker içinde + `prune-telemetry` ile manuel çalışır, sıkıştırma arşivi/saklama katmanı yok).

## 14. W7 (v0.16.0) — uçuş kalitesi, UX/güvenlik düzeltmeleri ve zincir 7 taban koşusu

W7'nin kapsamı: (a) max G ≤ 3,0 hedefi / kalkış geçişi (C1), (b) `profile.approach_speed` eşlemesi (C3), (c) zincir 7 aynı-tohum aksiyonsuz taban koşusu, (d) 5 ajanlı kullanıcı deneyimi denetimi ve 5 ajanlı düzeltme dalgası (A1–A5). Kuyruk şeması `w6_queue/3`, 9 sözleşme şeması değişmedi; sürüm 0.16.0.

### 14.1 Kalkış geçişi ve G sıçramaları (C1 — `px4_twin/controller.py`, `runner_jsbsim/flight.py`)

- **Kök neden (ölçüm):** Faz 0'da `PX4Twin.step` hız PI'ı `_SPD_TARGETS_KT[0] = 180 kt` ile uçağı pistte 180,6 kt'de tutuyordu; F-16 bu hızda burnunu kaldıramıyor (rotasyon ~205–220 kt). t=40,0 s'deki sabit zamanlı faz 0→1 geçişinde taban otopilot `phase < 5 → gear=0` yazıp takımı yerde topluyor, AGL 5,5→2,4 ft; **nz −4,44 g** (t=40,825 s; yan rüzgârda 5,28 g). İkinci sıçrama: yan rüzgârda faz 0 yuvarlanmasında aileron ±0,30 roll-rate limit-cycle zıplaması (2,9 g). Gizli regresyon: kalkış düzelince `flap_gear` tam arızası takımı yukarıda donduruyor; düşük sürüklemeli göbek inişi 45 ft kapısına 250–310 kt ile gelip `no_touchdown_float` üretiyordu.
- **Düzeltmeler:** faz 0 hız PI'ı kapalı (askeri güç rampası; ~22–26 s'de kalkış, t=40'ta ~500–960 ft; açık `speed_fps` override'ı hariç); faz 1 bumpless devir (yerde/`on_ground` → faz 0 rotasyon yasası birebir; <200 ft kalkış tırmanışı 0,16; 200→600 ft doğrusal harman; >600 ft eski yasa); faz 0 & AGL<30 ft aileron tavanı 0,10; `flight.py` takım WOW/AGL koruması (`phase < 5` → `gear_cmd = 0.0 if agl > 150 else 1.0`); opsiyonel `gear_up` ikiz anahtarı (`STATE_KEYS` 10 zorunlu anahtar değişmedi) + faz 5 göbek inişi yasası (batış ön-yükü +24 fps, dalış tabanı −0,24 rad); takım yukarı kilitli göbek inişinde 45 ft gear-down flare servosu atlanır; elevator komut LPF τ=0,08 s. `_VC_LAW_ENABLED=False` aynen korundu.
- **Gerçek uçuş önce/sonra:**

| Set | Önce | Sonra |
|-----|------|-------|
| Temiz demo 4'lüsü (`demo_axes(4)`) | 4/4 full; max G 4,443 / 4,028; batış 0,442 / 0,330 m/s | 4/4 full; max G **1,748 / 1,926**; batış 0,449 / 0,331 m/s |
| Geniş sonda 18 (0/20/40 kt × 0/90/180° × none/engine) | 16/18 full; **18/18 >3 g**; max 5,278; ort 4,279 | 16/18 full (aynı 2 partial); **0/18 >3 g**; max 2,412; ort 1,928 |
| W7 90 resmi set | 74 full / 12 partial / 4 fail; >3 g 54/90; p99 5,278; ort 3,421 | **80 full / 6 partial / 4 fail**; >3 g **14/90**; p99 **4,051**; ort 2,294 |

- **Kalan >3 g (dürüst):** 13/14 iş `sensor_noise` (theta gürültüsünün sonlu-fark rate tahmini → elevator/pitch döngüsü; 3,06–4,05 g; 11 full, 1 partial, 1 hard_landing). Alternatifler (kayan pencere regresyonu, p/q ek LPF, p/r filtreleri) temiz uçuşta 3,7–4,6 g limit-cycle üretti → reddedildi. 1 iş `cg_shift` hard_landing (064; 1,13 m/s, ~210 kt). Hard_landing 2→2, crash 2→2 (tailstrike 0). Testler: yeni `tests/test_flight_quality.py` 10, `test_flight_wiring.py` `gear_up` opsiyonel anahtarıyla güncel, `px4_twin.verification` 29/29.

### 14.2 `profile.approach_speed` eşlemesi (C3 — `scenarios/mission.py`)

`PROFILE_APPROACH_SPEED_TARGET = "profile.approach_speed"` ve `APPROACH_SPEED_TARGETS = (APPROACH_SPEED_MARGIN_TARGET, PROFILE_APPROACH_SPEED_TARGET)` eklendi; `apply_profile_actions` iki hedefi de YAKLAŞMA fazı hızına aynı kuralla uygular (adım `sign × weight × 5,0 kt`, bant `[40,0, 200,0]` kt, `bound` raporu, sıfır harekette `skipped`, sırayla istifleme, girdi profili değişmez); bilinmeyen hedef gerekçesi iki hedefi listeler; `airframe/evolve.py` TargetSpec notu + `scenarios/README.md` güncel. `tests/test_mission.py` 22 → **36** (+14).

### 14.3 Zincir 7 aynı-tohum aksiyonsuz taban koşusu — dürüst düzeltme

v0.15.0 (`a03d051`) worktree'sinden, gen_000 tanımlarıyla (`aircraft_def.json` + `autopilot_def.json`), evrilmiş her neslin seed'i ve havuzuyla (44–47), `use_twin_commands=True` ve 20 senaryoyla koşuldu (`artifacts/w7_baseline/baseline_summary.json`):

| Nesil (seed) | Taban (aksiyonsuz) tam başarı / max G p99 / skor | Zincir 7 evrilmiş | Senaryo bazında aynı outcome |
|--------------|---------------------------------------------------|-------------------|------------------------------|
| gen_001 (44) | %80 · 5,691 · 0,375 | %80 · 5,442 · 0,375 | **20/20** |
| gen_002 (45) | %90 · 6,188 · 0,425 | %90 · 6,085 · 0,425 | **20/20** |
| gen_003 (46) | %90 · 5,316 · 0,425 | %90 · 5,244 · 0,425 | **20/20** |
| gen_004 (47) | %80 · 5,432 · 0,400 | %80 · 5,995 · 0,400 | **20/20** |

**Bulgu:** Evrilmiş her nesil, gen_000 tanımlarıyla aynı seed havuzunda ve aynı twin-real modunda koşulduğunda **birebir aynı outcome'ları** veriyor (skorlar aynı; yalnız max G p99 küçük farklarla). Yani zincir 7'deki gen_000 %35 → gen_001–004 %80–90 farkı evrim aksiyonlarından değil; gen_000'ın `use_twin_commands=False` (fallback) ile, evrilmiş nesillerin `use_twin=True` (real twin) + farklı seed havuzlarıyla koşulmasından gelir. README "Zincir 7" bölümüne dürüst düzeltme eklendi; KALAN'a "tabanı twin-real yap + aksiyonsuz A/B otomatiği" maddesi eklendi. (Not: bu, `run_generations`'ın taban çağrısının `use_twin_commands` vermemesinden kaynaklanan tasarım kusurudur; zincir 7 sayıları bu haliyle "evrim kazancı" olarak sunulamaz.)

### 14.4 UX denetimi (5 ajan) + düzeltme dalgası (A1–A5)

- **Denetim:** D1 (arayüz JS/HTML), D2 (panel API/sunucu/auth), D3 (motor/kuyruk/araç/senaryo/sözleşme), F1 (panel eksik özellikleri), F2 (panel dışı CLI/araç/doküman) — salt-okunur, çoğu bulgu geçici kuyruk + gerçek HTTP/sahte-DOM/sonda ile kanıtlı. Birleştirilmiş rapor: **`docs/ux_audit_report.md`** (54 hata: 2 Kritik, 10 Yüksek, 28 Orta, 14 Düşük; 36 eksik özellik: 11 P1, 19 P2, 6 P3).
- **Düzeltme dalgası (5 ajan, dosya sahipliği ayrık):**
  - **A1 — `admin/assets.py`:** arayüz yeniden yazıldı (~5296 satır, 259 KB): H10, H11, H27–H36, H43–H49 + F01–F18 (Kuyruk sayfalama + outcome/parti/altyapı/reuse filtreleri; ilerleme %/ETA + görünür hata dilimi + doğru durum; "Değerlendirmeyi indir ▾" JSON/Kırılım CSV/İşler CSV/Karşılaştırma CSV/Telemetri CSV; iş detayı çekmecesi + zaman çizelgesi + aksiyonlar + `&job=`; "Kullanıcılar" sekmesi; denetim çekmecesi + eylem/aktör filtresi; giriş/oturum UX (parola göster, Caps Lock, `expires_at` geri sayım, token formu, çıkış onayı, builder koruması); not/klonla; toplu seçim + `retry-failed status` + onay modalı; Senaryo Listesi doğrulama/yardım/canlı tahmin/ağırlık tablosu; CSV şablon/önizleme/öncelik/deneme/tohum/hata raporu; eval sayfa boyutu/sıralama/ilk-son; kırılım/RCA/outcome tıklama süzgeci + terim sözlüğü; etkileşimli telemetri (hover/zoom/pan/legend/resize/tüm kolonlar); sistem kartı + işçi config + kopyalanabilir komut; erişilebilirlik/klavye/kopyala; `tr-TR` biçim; parti/iş silme + çoklu silme + telemetri budama). Doğrulama: `node --check`, sahte-DOM 8 senaryo, gerçek sunucu dumanı, headless Edge ekran görüntüleri; yeni `tests/test_admin_ui_assets.py` (9).
  - **A2 — `admin/server.py`, `admin/auth.py`, yeni `admin/tls.py`:** H01 (oturum her istekte kullanıcı dosyasından tazelenir: silinen → 401, rol değişimi anında), H07 (katı tamsayı, 64-bit sınır, `OverflowError` → 400, genel 500 JSON), H08 (`Content-Length` katı, `Transfer-Encoding` reddi, tembel gövde, 4 MB JSON / 32 MB import), H09 (kullanıcı 5 / IP 20 hata / 300 sn → 429 + `Retry-After`; `auth.login_failed` audit; parola ≥8), H11-part (katı bool/seed/max_attempts/priority/def_key), H13 (`create_batch(enqueue=)`), H22 (`RecursionError`/NaN/Infinity/derinlik), H23 (telemetri 422/413, tek geçiş), H24 (TLS handshake worker thread'de, 10 sn; `FakeContext` testi), H25 (`Content-Type: application/json` → 415, `Origin` kontrolü → 403, boş gövde → 400), H26 (import 20 000 satır, keşif `os.walk` + gizli dizin + TTL önbelleği), H37, H38 (`compare_digest`, log maskeleme, güvenli HTML kaçışı), H39 (users modunda viewer/operator'a yol/autopilot_def gizleme; `run_dir` `runs_root` altında mı), H41 (HEAD/OPTIONS JSON + 405/500 JSON), H42 (`sqlite3.Error` → rc 2; `session_hours ≤ 720`; `iterations ≤ 5 000 000`; users `version` tam sayı 1). Yeni uçlar: `GET/POST /api/users` (admin, users modu; audit `user.add/remove/set-role/set-password`), `GET /api/jobs/<id>/telemetry?format=csv`, `POST /api/batches/<id>/notes` (operator; `batch.notes`), `retry-failed` `status`, `/api/jobs` + parti işleri `infra_failure`/`reused`, `DELETE /api/jobs/<id>` (admin; terminal; `job.delete`), `GET /api/storage`, `POST /api/telemetry/prune` (admin; `telemetry.prune`), `/api/me.expires_at`. CLI: `admin.auth set-password`, `rotate-secret`, `--password-stdin`, `list-users --with-last-login`, `--version`, dostu port hatası, `EVO_USERS_FILE`; `admin/tls.py gen/check` (openssl; yoksa Türkçe hata rc 2). Testler: auth 25, server 40, evaluation 15, sql_eval 11, users_api 9, security 21, tls 10 = **131**.
  - **A3 — `engine/store.py`, `engine/tools.py`, `engine/__init__.py`:** store sözleşmesi (`create_batch(enqueue:)` atomik canceled, `retry_failed(status:)`, `list_jobs/count_jobs(infra_failure, reused)`, `list_audit(actor:)`, `set_batch_notes`, `delete_job`, `prune_audit`), H02, H04, H14, H17, H18 (LIKE `ESCAPE`, doğrulamalar), H52 (sürüm kontrolü DDL'den önce, `.bak-*` yedeği, `migration_note`), iptalde `worker_id=NULL`, bozuk JSON dayanıklılığı; tools: `doctor`, `workers`, `jobs`, `job cancel|retry`, `batch cancel|retry-failed|delete|notes`, `audit` (listele/dışa aktar/buda), `backup`, `vacuum`, `set-default-def` (`--dry-run|--yes`, `--json`, audit aktörü `cli`), H16/H20/H06-prune, G08/G11/G07/G12. Testler: yeni `tests/test_store_w7.py` 17, `tests/test_tools_cli.py` 17 (store+tools 77).
  - **A4 — `engine/worker.py`, `runner_jsbsim/runner.py`, `scenarios/batch.py`, `scenarios/models.py`:** H05 lease yenileme thread'i (`lease_s/3`; `heartbeat_interval_s=0`'da da), H06 runner `safe_name` + `.flight_result.json` temizliği (iptal/politika/gzip/prune) + `first` kotası senaryo başına, H12 `Hata:`/rc 2 + `complete/fail/...` kısa backoff'lu `_retry_db` + döngü `db_error`, H15 havuz zaman aşımında `terminate()+join()` + taze havuz, H19 `runs/<batch>/cancel/<worker>-<chunk_seq>-cancel/`, H03 boş zorunlu hücre satır hatası, H50 kaçış simetrisi (çok tırnaklı) + `.strip()` kaldırma (+ H40 `scenario_id` kaçışı), H51/G09 (`--weighted` takma adı, `Hata:` rc 2, `--out` uyarısı), H53 model doğrulamaları, H54 (argüman doğrulama, Ctrl+C 130), G03 (`--progress-interval`, `--log-file`, `--stop-file`, `reason="stopped"`), G17 (`--smoke-gen` anlamlı: count=3/seed=42/workers=1/out-dir varsayılanı; ImportError → `Hata:` rc 2), `--version`, `EVO_QUEUE`/`EVO_RUNS_DIR`, migration bildirimi. Testler: `test_worker_robustness` 22, `test_scenarios_validation` 35, `test_runner_cli` 5, `test_runner_cancel` +1.
  - **A5 — README/docs/scripts/orchestrator:** `scripts/_demo_common.py` (`PanelClient`, `http_json`, `wait_settled`, `wait_all_running`, `worker_command`, `unique_summary_path`…), `scripts/README.md`, 3 betik ortak modüle geçti; `w63_demo` retention yaşı `max(3,0, gün+1)` (H54; `--telemetry-retention-days 14` canlı BAŞARILI), `w6_demo` ok koşuluna motor çıkış kodları/timeout, `w7_batch` çakışmasız özet adı + `AdminApp` hata yakalama + sıkı `ok`; `orchestrator.__version__`/`--version`, `run` → `run-gens` yönlendirmesi + rc 2 + önceki koşum uyarısı (`--resume` ertelendi); `README.md` v0.16.0 (Hızlı Başlangıç, varsayılan yollar tablosu, Sorun Giderme), yeni `docs/operator_guide.md` (30 KB, 10 bölüm).
- **Kapsam:** 54/54 hata ele alındı (H21 kısmi: 30 sn soket zaman aşımı var, bağlantı semaforu yok; H24/G16 TLS canlı testi ortamda `openssl` olmadığından sahte bağlam/sahte `subprocess.run` ile); 36/36 eksik özellik (35 tam; G13 `run-gens --resume` ertelendi, `run` yönlendirmesi + uyarı var; F13 hızlı süzgeç 20 000 iş sınırına kadar tarar; G15 yaygın-parola kara listesi yok — parola ≥8).
- **Dürüst sınırlar (UI):** Gerçek tarayıcıda görsel/etkileşim testi yalnız headless Edge ekran görüntüsüyle yapıldı (jsdom/playwright yok); A1'in sahte-DOM harness'i 8 senaryo + gerçek sunucu sözleşme dumanı geçti. F05'te kendi hesabını silme istemcide kapalı; "son admin" koruması sunucu hatası toast'ı ile gösterilir.

### 14.5 W7 resmi A/B koşusu ve doğrulama

`python scripts/w7_batch.py --queue artifacts/w7_quality/queue.sqlite3 --runs-dir artifacts/w7_quality/runs --label "W7 sonrasi" --workers 5 --chunk 10 --pool-mode persistent --telemetry-mode failed --compare-with-batch b20261222-070237-49c3` → BAŞARILI (90/90 done, 178,9 sn; 5 işçi, `use_twin_commands=True`):

```
W7 oncesi  (b20261222-070237-49c3): full 74 · partial 12 · failure 4 · p99 5.278 · ort 3.421 · >3g 54/90
W7 sonrasi (b20261222-090127-1afb): full 80 · partial  6 · failure 4 · p99 4.051 · ort 2.294 · >3g 14/90
/api/compare deltası: full_success_rate +0.0667 · partial −0.0667 · crash 0.0 · max_g_p99 −1.2268 · avg_max_g −1.1264
```

- Özet dosyaları: `artifacts/w7_quality/w7_W7_oncesi.json`, `w7_W7_sonrasi.json`, `w7_W7_sonrasi_compare.json`; batch özetleri script çıktısında (öncesi 74 full/12 partial/4 failure: crash 2, hard_landing 2; sonrası 80 full/6 partial/4 failure: crash 2, hard_landing 2; sebepler goaround_abort 5, shear_energy_unmanaged 5, no_touchdown_float 1).
- **Panel dumanı (headless Edge, gerçek sunucu `admin.server --queue artifacts/w7_quality/queue.sqlite3 --runs-root artifacts/w7_quality/runs --port 8765`):** Dashboard ve Değerlendirme sekmeleri sorunsuz render; "Kullanıcılar" sekmesi, Sistem ve depolama kartı (106 dosya · 120,0 MB + Telemetriyi buda), kopyalanabilir `--queue` yollu motor komutu, "Değerlendirmeyi indir ▾", "? Terimler", "Yeniden dene (hepsi 0 + iptal 0)", "Seçilenleri yeniden dene", "Notu düzenle", "Bu ayarları yükle", `tr-TR` sayı biçimi, tıklanabilir RCA/outcome/kırılım çipleri ve kova içi sayaçlar doğrulandı.
- **Testler:** tam `pytest` **711 passed** (ikinci koşu 96,96 sn; ilk tam koşuda tek seferlik bir soket zaman aşımı görüldü, tek başına ve sonraki tam koşuda geçti — C1'in arka plan sondalarının bitişiyle çakışma olarak değerlendirildi, tekrarlanmadı); `ruff check .` temiz; `px4_twin.verification` 29/29; `scripts/w6_demo.py` (2 uçuş) ve `scripts/w63_demo.py --telemetry-retention-days 14` canlı BAŞARILI (A5); `test_admin_ui_assets` 9.
- **Sürüm:** `pyproject.toml`/`CITATION.cff` 0.16.0; editable metadata `pip install -e . --no-deps` ile tazelendi (`--version` 0.16.0).

### 14.6 W6.2/W6.3 ile karşılaştırma (kümülatif)

| Sürüm | Dalga | Test |
|-------|-------|------|
| 0.12.0 | W6 (kuyruk + panel + CSV) | … |
| 0.13.0 | W6.1 (sertleştirme) | 393 |
| 0.14.0 | W6.2 (ölçek/adalet/dayanıklılık) | 429 |
| 0.15.0 | W6.3 (güvenlik/ölçek/SQL/sözleşme) | 500 |
| 0.16.0 | W7 (uçuş kalitesi + UX/güvenlik düzeltmeleri + zincir 7 tabanı) | **711** |

### 14.7 W7 sonrası kalan açıklar (dürüst)

1. **A5 yaklaşma-hız yasası (VC law)** hâlâ kapalı (`_VC_LAW_ENABLED=False`): gaz hedefi uyumu + kapı-altı pitch-down düzeltmesiyle yeniden açılması W7'de yapılmadı.
2. **max G > 3 g:** temiz demo 1,75–1,93 g ve 18'lik sonda 0/18; W7 90'da 14/90 >3 g (13 `sensor_noise`, 1 `cg_shift` hard_landing 3,77 g). Gürültü-farkındalıklı süzgeç / gerçek p,q,r durum sözleşmesi sonraki dalga.
3. **Kooperatif iptal tek uçuşun (`run_flight`) ortasında kesmez** (C4 yapılmadı).
4. **Zincir 7 dersi:** taban ile evrilmiş nesiller aynı twin modunda değildi ve aksiyonsuz taban evrilmişlerle birebir aynı outcome'ları verdi; sonraki zincirlerde `run_generations` tabanı twin-real + otomatik aksiyonsuz A/B gerekli.
5. **Denetim kalanları:** G13 `run-gens --resume` ertelendi; TLS canlı el sıkışma/`admin.tls gen` gerçek `openssl` ile denenmedi; H21 bağlantı semaforu yok (30 sn soket zaman aşımı var); G15 yaygın-parola kara listesi yok; 2FA/oturum iptal listesi yok; F13 hızlı süzgeç 20 000 iş sınırı.
6. **Önceki KALAN'lardan açık:** morfoloji geri beslemesi (Tier-1 hâlâ paket-içi f16), span cezası, Tier-2 toplu doğrulama, telemetri arşivleme/zamanlanmış saklama, çok büyük partide `done_summaries`/`scenario_map` akışlı hâle getirme + breakdown önbelleği, kullanıcı dosyası yazma kilidi + çok makine dağıtımı, ileri şema migration aracı, LQR/MPC.
