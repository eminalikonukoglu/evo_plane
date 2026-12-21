# engine — Tek Kuyruk + Motor İşçisi (W6 / W6.1)

plan.md §15 (W6) karşılığı: **tek kuyruk** (`store.py`) ve kuyruktan çeken
**motor işçisi** (`worker.py`). Sahiplik: **A1** (`contracts/OWNERSHIP.toml`).

```
panel / CLI ──► [SQLite kuyruk: artifacts/w6_queue/queue.sqlite3] ◄── claim/complete ── engine.worker #1..#N
                     engine/store.py (WAL, w6_queue/2)                         └──► artifacts/w6_runs/<batch_id>/
```

## Dosyalar

| Dosya | İçerik |
|-------|--------|
| `store.py` | `QueueStore`: `meta`, `batches`, `jobs`, `workers` tabloları. `create_batch` (reuse: `scenario_hash + def_hash`), atomik `claim` (öncelik + id, `attempts+1`, lease token/süre; `cancel_requested=1` işleri almaz), süresi dolan lease kurtarma, `renew_lease`, `complete` (`infra_failure=`), `fail` (gecikmeli retry), `retry_job`/`retry_failed` (bayrakları sıfırlar), `cancel_job`/`cancel_batch`, kooperatif iptal (`request_cancel` → `"canceled"`/`"cancel_requested"`/`None`, `cancel_running(job_id, lease_token=…)`, `is_cancel_requested`), `delete_batch` (running engeli), `stats` (`infra_failures`), `list_batches`, `list_jobs`, `get_job` (`cancel_requested`, `infra_failure`), `evaluation_inputs`, işçi kaydı/kalp atışı (`register_worker`, `heartbeat_worker`, `touch_worker` — yalnız kalp atışı/durum/güncel iş, `stop_worker`, `list_workers`). Şema sürümü `meta.schema_version = "w6_queue/2"`; `w6_queue/1` dosyaları açılışta otomatik `ALTER TABLE jobs ADD COLUMN` (`cancel_requested`, `infra_failure`, varsayılan 0) ile yükseltilir, bilinmeyen sürüm açık hatayla reddedilir. |
| `worker.py` | `run_worker(...)` + CLI. Kuyruktan parça (`--chunk`) çeker, partiye göre gruplar, `runner.run(scenarios, "", autopilot_def, telemetry_dir=…, use_twin_commands=…, cruise_speedup=…)` çağırır (varsayılan: `runner_jsbsim.runner.Tier1Runner`, tembel import). Uzun runner çağrısında daemon kalp atışı thread'i (`heartbeat_interval_s`, varsayılan 10 sn; `<=0` kapalı) `QueueStore(store.path)` ile `touch_worker` çağırır. Her iş için `runs/<batch_id>/summaries/<scenario_id>.json` yazılır; `cancel_requested=1` işler runner öncesi/sonrası `cancel_running` ile `canceled` olur (özet yazılmaz). `outcome="failure"` + boş `failure_reasons` + `max_g=0.0` → `complete(infra_failure=True)`. |

## Komut

```powershell
python -m engine.worker --queue artifacts\w6_queue\queue.sqlite3 ^
    --workers 5 --chunk 10 --poll 1.0 --lease 600 --retry-delay 5 ^
    --runs-dir artifacts\w6_runs --telemetry-mode failed --telemetry-gzip
```

| Bayrak | Anlam |
|--------|-------|
| `--workers N` | Tier-1 işçi süreç sayısı (1 = aynı süreçte seri koşum, JSBSim bir kez yüklenir) |
| `--chunk N` | Tek `claim`'de iş sayısı (parti başına ayrı koşulur) |
| `--poll S` / `--lease S` / `--retry-delay S` | Boş bekleme / lease süresi / başarısız işin tekrar beklemesi |
| `--runs-dir DIR` | Çıktı kökü (`runs/<batch_id>/summaries`, `telemetry`) |
| `--telemetry-mode {all,failed,first,none}` | Telemetri saklama kipi (varsayılan `none`): `all` hepsi, `failed` yalnız `outcome != full_success` (veya `infra_failure`) işler, `first` ilk `N` iş (mevcut dosyalar restart'ta korunur), `none` telemetri üretilmez |
| `--telemetry-first N` | `first` kipinde saklanacak ilk iş sayısı (varsayılan 1) |
| `--telemetry-gzip` | Kalan telemetri `.csv` dosyalarını `.csv.gz` yapar, orijinali siler |
| `--telemetry` | Eski bayrak (100 Hz telemetri); verilirse `--telemetry-mode` ne olursa olsun kip `all` kabul edilir |
| `--heartbeat-interval S` | Uzun koşumda kalp atışı thread'i aralığı sn (varsayılan 10; `<=0` kapalı) |
| `--once` | Kuyruk boşalınca çık (gecikmeli retry bekleyenleri bekler) |
| `--max-chunks N` / `--idle-exit S` | N parça sonra çık / S sn boşta kalınca çık (0 = kapalı) |
| `--worker-id ID` / `--quiet` | İşçi kimliği (varsayılan otomatik) / ilerleme satırlarını basma |

## Davranış notları

- **Durumlar:** `pending → running → done | failed`; `pending → canceled`;
  `running → canceled` (kooperatif iptal); `failed | canceled → pending` (retry).
  `done` + `reused=1`: aynı fiziksel senaryo + aynı tanım paketi daha önce
  koşuldu → sonuç kopyalanır, uçuş yok.
- **Kooperatif iptal:** `request_cancel` bekleyen işi hemen `canceled` yapar;
  çalışan işe `cancel_requested=1` koyar (`"cancel_requested"` döner). İşçi
  runner öncesi ve sonrası bu işareti kontrol eder, işi `cancel_running` ile
  `canceled` yapar (özet yazılmaz, `complete`/`fail` çağrılmaz; `jobs_canceled`
  sayılır, ilerleme satırında "… iptal" görünür). Lease'i dolan
  `cancel_requested` iş `pending`'e değil `canceled`'a düşer
  (`error="kullanıcı isteğiyle iptal edildi (lease doldu)"`). `cancel_job`
  yalnız bekleyenleri iptal etmeye devam eder.
- **Kalp atışı:** her döngüde `workers` tablosuna yazılır; runner çağrısı
  sürerken daemon thread `touch_worker(worker_id, status="running",
  current_job="<batch_id>:N iş")` ile yalnız `heartbeat_at/status/current_job`
  günceller (sayaçlar korunur, thread hataları yutulur, chunk bitince join).
- **Altyapı hatası:** özet `outcome="failure"`, `failure_reasons=[]` ve
  `max_g=0.0` ise (watchdog/istisna düşmesi) iş yine `done` olur ama
  `infra_failure=1` + `error="altyapı hatası (watchdog/istisna düşmesi?)"`
  işaretlenir; `stats.infra_failures` sayar.
- **Lease:** her parça koşumundan hemen önce `renew_lease` ile uzatılır; motor
  çökerse lease'i dolan işler bir sonraki `claim`'de kurtarılır (deneme hakkı
  bittiyse `failed`).
- **Hata yolları:** runner istisnası → parçadaki tüm işler `fail(retry=True)`;
  özet dönmeyen iş aynı yolla denenir; geçersiz `flight_summary` (ör. bilinmeyen
  `outcome`) retry'sız `failed` olur.
- **Tanım paketi:** `{aircraft_def, autopilot_def, options}`; `options`
  `use_twin_commands` (varsayılan `true`) ve `cruise_speedup` (varsayılan `1.0`).
  Tier-1 uçuşu paket-içi f16 modelini kullanır (`aircraft_def` uçuş fiziğini
  değiştirmez; `autopilot_def` + `options` etki eder).
- **`wall_s`:** `flight_summary` duvar süresi taşımaz; iş kaydına yalnız tek
  işlik parçada (parça süresi) ya da özette sayısal `wall_s` varsa yazılır.
- **Telemetri dosya adı:** `telemetry/<safe_name(scenario_id)>.csv` (veya `.csv.gz`).
- Testler: `tests/test_queue_store.py` (18), `tests/test_engine_worker.py` (20,
  sahte runner — gerçek uçuş yok). Ayrıntı: `docs/w6_queue_admin_report.md`.
