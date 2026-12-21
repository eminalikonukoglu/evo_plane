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
- **`probability`** — eksen ağırlıklarının (varsayılan eşit) çarpımı; tam
  çarpımda toplam 1'e eşittir (otomatik çizilen başlangıç fazı dağılımı hariç).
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
8. **Olasılık kolonu:** `probability` eksen ağırlıklarının çarpımıdır; otomatik
   (tohumlu) çizilen başlangıç fazının dağılım ağırlığını içermez. Ağırlıklı
   modda aynı kombinasyon birden çok kez gelebilir (satır başına ayrı kimlik).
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
