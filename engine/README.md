# engine — Tek Kuyruk + Motor İşçisi (W6)

plan.md §15 (W6) karşılığı: **tek kuyruk** (`store.py`) ve kuyruktan çeken
**motor işçisi** (`worker.py`). Sahiplik: **A1** (`contracts/OWNERSHIP.toml`).

```
panel / CLI ──► [SQLite kuyruk: artifacts/w6_queue/queue.sqlite3] ◄── claim/complete ── engine.worker #1..#N
                     engine/store.py (WAL, w6_queue/1)                         └──► artifacts/w6_runs/<batch_id>/
```

## Dosyalar

| Dosya | İçerik |
|-------|--------|
| `store.py` | `QueueStore`: `meta`, `batches`, `jobs`, `workers` tabloları. `create_batch` (reuse: `scenario_hash + def_hash`), atomik `claim` (öncelik + id, `attempts+1`, lease token/süre), süresi dolan lease kurtarma, `renew_lease`, `complete`, `fail` (gecikmeli retry), `retry_job`/`retry_failed`, `cancel_job`/`cancel_batch`, `delete_batch` (running engeli), `stats`, `list_batches`, `list_jobs`, `get_job`, `evaluation_inputs`, işçi kaydı/kalp atışı (`register_worker`, `heartbeat_worker`, `stop_worker`, `list_workers`). Şema sürümü `meta.schema_version = "w6_queue/1"` — farklı sürümlü dosya açık hatayla reddedilir. |
| `worker.py` | `run_worker(...)` + CLI. Kuyruktan parça (`--chunk`) çeker, partiye göre gruplar, `runner.run(scenarios, "", autopilot_def, telemetry_dir=…, use_twin_commands=…, cruise_speedup=…)` çağırır (varsayılan: `runner_jsbsim.runner.Tier1Runner`, tembel import). Her iş için `runs/<batch_id>/summaries/<scenario_id>.json` (+ `--telemetry` ile `telemetry/<scenario_id>.csv`) yazılır ve `complete`/`fail` işlenir. |

## Komut

```powershell
python -m engine.worker --queue artifacts\w6_queue\queue.sqlite3 ^
    --workers 5 --chunk 10 --poll 1.0 --lease 600 --retry-delay 5 ^
    --runs-dir artifacts\w6_runs --telemetry
```

| Bayrak | Anlam |
|--------|-------|
| `--workers N` | Tier-1 işçi süreç sayısı (1 = aynı süreçte seri koşum, JSBSim bir kez yüklenir) |
| `--chunk N` | Tek `claim`'de iş sayısı (parti başına ayrı koşulur) |
| `--poll S` / `--lease S` / `--retry-delay S` | Boş bekleme / lease süresi / başarısız işin tekrar beklemesi |
| `--runs-dir DIR` / `--telemetry` | Çıktı kökü / 100 Hz telemetri CSV'lerini de yaz |
| `--once` | Kuyruk boşalınca çık (gecikmeli retry bekleyenleri bekler) |
| `--max-chunks N` / `--idle-exit S` | N parça sonra çık / S sn boşta kalınca çık (0 = kapalı) |
| `--worker-id ID` / `--quiet` | İşçi kimliği (varsayılan otomatik) / ilerleme satırlarını basma |

## Davranış notları

- **Durumlar:** `pending → running → done | failed`; `pending → canceled`;
  `failed | canceled → pending` (retry). `done` + `reused=1`: aynı fiziksel
  senaryo + aynı tanım paketi daha önce koşuldu → sonuç kopyalanır, uçuş yok.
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
- Testler: `tests/test_queue_store.py` (11), `tests/test_engine_worker.py` (10,
  sahte runner — gerçek uçuş yok). Ayrıntı: `docs/w6_queue_admin_report.md`.
