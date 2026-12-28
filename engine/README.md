# engine — Tek Kuyruk + Motor İşçisi (W6 / W6.1 / W6.2 / W6.3 / W7)

plan.md §15 (W6) karşılığı: **tek kuyruk** (`store.py`) ve kuyruktan çeken
**motor işçisi** (`worker.py`). Sahiplik: **A1** (`contracts/OWNERSHIP.toml`).

```
panel / CLI ──► [SQLite kuyruk: artifacts/w6_queue/queue.sqlite3] ◄── claim/complete ── engine.worker #1..#N
                     engine/store.py (WAL, w6_queue/3)                         └──► artifacts/w6_runs/<batch_id>/
```

## Dosyalar

| Dosya | İçerik |
|-------|--------|
| `store.py` | `QueueStore`: `meta`, `batches`, `jobs`, `workers`, `audit` tabloları. `create_batch` (reuse: `scenario_hash + def_hash`), atomik `claim` (`aging_s=3600.0` ile yaşlanmalı öncelik: `priority + MAX(0.0, now - created_at) / aging_s`; `aging_s <= 0` → eski `priority DESC, id ASC`; `attempts+1`, lease token/süre; `cancel_requested=1` işleri almaz), süresi dolan lease kurtarma, `renew_lease`, `complete` (`infra_failure=`), `fail` (gecikmeli retry), `retry_job`/`retry_failed` (bayrakları sıfırlar), `cancel_job`/`cancel_batch`, kooperatif iptal (`request_cancel` → `"canceled"`/`"cancel_requested"`/`None`, `cancel_running(job_id, lease_token=…)`, `is_cancel_requested`), `delete_batch` (running engeli), denetim kaydı (`add_audit(actor, action, *, target="", detail="", now=None) -> id`; `list_audit(*, limit=50, action=None)` — en yeni önce `at DESC, id DESC`, alanlar `id, at, actor, action, target, detail`; `limit < 1` → `ValueError`, `limit > 500` → 500'e kırpılır, `AUDIT_LIST_MAX_LIMIT = 500`; `action` süzgeci eylem adına bakar), `count_jobs(*, batch_id=None, status=None, outcome=None, search=None)` (`list_jobs` ile aynı süzgeç anlamı, aynı `status` enum doğrulaması), `stats` (`infra_failures`), `list_batches`, `list_jobs`, `get_job` (`cancel_requested`, `infra_failure`), `evaluation_inputs`, W6.3 SQL tarafı değerlendirme agregasyonu (W12.6 A3: `infra_failure=1` uçuş sonucu sayılmaz): `evaluation_aggregates(batch_id)` (parti yoksa `None`; `counts`, `infra_failures` (`done` + `infra_failure=1` sayısı), `done` (infra dâhil tüm `done`), `outcomes` yalnız `status='done' AND COALESCE(infra_failure,0)=0`, `crash` (aynı süzgeç + `json_each` ile `"crash"`), `tailstrikes` (aynı süzgeç + `json_extract(summary_json,'$.tailstrike') = 1`), `max_g` `{min,max,mean,p99,count}` ya da `None` (aynı süzgeç; p99 `metrics.engine._percentile` tavan indeks kuralı), `probability_mass_done` (infra hariç), `probability_mass_all` (tüm işler), `weighted` `{success,partial,failure,max_g_sum,max_g_mass}` (infra hariç)), `breakdown_aggregates(batch_id, *, mtow_kg=12000.0)` (parti yoksa `None`; `admin.evaluation` ile birebir 5 boyut/kovalar, sabit sıra hız/yön/kütle, `(-n, key)` arıza türü/faz; kova alanları `key, n, evaluated, full_success, partial_success, failure, max_g_sum, max_g_count, probability_sum, weighted_done_mass, weighted_success`; `n` ve `probability_sum` tüm işler, `evaluated`/outcome/`max_g`/ağırlıklı toplamlar `status='done' AND COALESCE(infra_failure,0)=0` işler; boş kova yok), `done_summaries(batch_id)` (`id ASC`; yalnız `status='done' AND COALESCE(infra_failure,0)=0` çözülmüş özetler), `scenario_map(batch_id)` (`scenario_id → scenario`, tüm işler), `failure_reason_counts(batch_id, *, limit=20)` (`failure_reasons_json` geçerli JSON dizisi olan işlerde `json_each` ile sebep sayımı; bozuk JSON/dizi olmayan satırlar ve dizi/nesne öğeleri atlanır, skalerler eski `str(reason)` karşılığına çevrilir; sıra sayı azalan, eşitlikte ilk görülme `MIN(id * 1000000 + öğe sırası)` artan; `limit < 1` → `[]`, bilinmeyen parti → `[]`; dönen kayıtlar `{reason, count}`), işçi kaydı/kalp atışı (`register_worker`, `heartbeat_worker`, `touch_worker` — yalnız kalp atışı/durum/güncel iş, `stop_worker`, `list_workers`). Şema sürümü `meta.schema_version = "w6_queue/3"`; `w6_queue/1` ve `w6_queue/2` dosyaları açılışta otomatik yükseltilir: eksik `jobs` kolonları (`cancel_requested`, `infra_failure`, varsayılan 0) `PRAGMA table_info(jobs)` kontrolüyle `ALTER TABLE jobs ADD COLUMN` ile eklenir, `audit` tablosu + `idx_audit_action` indeksi `CREATE ... IF NOT EXISTS` ile kurulur; bilinmeyen sürüm açık hatayla (`ValueError`) reddedilir. |
| `worker.py` | `run_worker(...)` + CLI. Kuyruktan parça (`--chunk`) çeker, partiye göre gruplar, `runner.run(scenarios, "", autopilot_def, telemetry_dir=…, use_twin_commands=…, cruise_speedup=…, aircraft_def=…)` çağırır (B1: `aircraft_def` yalnız bu parametreyi/`**kwargs` kabul eden runner'a geçir; `_PersistentPoolRunner` havuz `apply_async` argümanı 8. eleman olarak `aircraft_def`). Varsayılan runner çözümü `pool_mode` ile belirlenir: `auto` (varsayılan) `workers > 1` iken **`_PersistentPoolRunner`** (tek kalıcı `spawn` havuzu; parça başına yeni `Pool` yok), `workers == 1` iken süreç içi seri `Tier1Runner(workers=1)`; `persistent` kalıcı havuzu, `per_chunk` eski `Tier1Runner(workers)` davranışını zorlar; `runner=`/`runner_factory=` enjekte edilmişse o kullanılır ve `pool_mode` yok sayılır. Uzun runner çağrısında daemon kalp atışı thread'i (`heartbeat_interval_s`, varsayılan 10 sn; `<=0` kapalı) `QueueStore(store.path)` ile `touch_worker` çağırır. Her iş için `runs/<batch_id>/summaries/<scenario_id>.json` yazılır; `cancel_requested=1` işler runner öncesi/sonrası `cancel_running` ile `canceled` olur (özet yazılmaz; telemetri dosyası her kiplinde silinir). Özet `infra_failure=True` taşıyorsa ya da (bayraksız eski özetlerde) `outcome="failure"` + boş `failure_reasons` + `max_g=0.0` → `complete(infra_failure=True)` (W12.6: `_PersistentPoolRunner` düşen dilimlerde `infra_failure=True` + `infra_error` yazar). Üstel geri çekilme (iş başına) ve chunk-içi bisect retry aşağıda. W6.3: parça-içi kooperatif iptal gözcüsü (`cancel_poll_s=1.0` → `runs/<batch>/cancel/<safe_name(scenario_id)>.cancel` işaretleri; `cancel_poll_s<=0` kapalı) ve otomatik telemetri yaş politikası (`telemetry_retention_days=0.0` kapalı; `telemetry_retention_interval_s=3600.0`, `<=0` yalnız başlangıç). |

## W7 — kuyruk sözleşmesi ve panelsiz araçlar

### `store.py` değişiklikleri

- **`create_batch(..., enqueue: bool = True)`**: `enqueue=False` iken yeni (reuse
  edilmeyen) işler **aynı yazma işleminde** `status='canceled'` eklenir
  (`finished_at = updated_at = ts`, `cancel_requested = 0`, `worker_id = NULL`);
  reuse edilen `done` işler `done` kalır. Dönüş:
  `{"batch_id", "count", "pending", "reused", "canceled", "def_hash"}` —
  `pending` kuyruğa giren (enqueue=False iken 0), `canceled` doğrudan iptal
  edilen yeni iş sayısıdır. Ayrı `cancel_batch` çağrısı gerekmez (H13).
- **Reuse (H02/H14)**: kaynak sorgu yalnız `status='done' AND summary_json IS
  NOT NULL AND infra_failure = 0 AND error IS NULL` işleri kopyalar; kopyada
  `infra_failure=0`, `error=NULL` yazılır. Kopyalanan `summary_json` içindeki
  `scenario_id` yeni işin kimliğiyle yeniden yazılır (`failure_reasons_json`
  ve diğer özet alanları korunur) → `done_summaries` kimlikleri
  `scenario_map` anahtarlarıyla eşleşir (RCA bağlamı çalışır).
- **`retry_failed(*, batch_id=None, status=None, now=None)`**: `status=None` ya
  da `"both"` → failed + canceled (eski davranış); `"failed"` → yalnız failed;
  `"canceled"` → yalnız canceled; başka değer `ValueError`.
- **`list_jobs` / `count_jobs` süzgeçleri**: `infra_failure: bool | None = None`
  ve `reused: bool | None = None` (0/1; `_jobs_where` üzerinden aynı süzgeç;
  geçersiz değer `ValueError`).
- **`list_audit(*, limit=50, action=None, actor=None)`**: `actor` tam eşleşme
  süzgeci. **`prune_audit(older_than_days, *, now=None) -> int`**:
  `at < now − gün*86400` denetim kayıtlarını siler; `older_than_days` sonlu ve
  ≥ 0 değilse `ValueError`.
- **`set_batch_notes(batch_id, notes) -> bool`**: `batches.notes` günceller
  (parti yoksa `False`). **`delete_job(job_id) -> bool`**: yalnız terminal
  (`done`/`failed`/`canceled`) işi siler; yoksa/`pending`/`running` ise `False`.
- **H04**: `fail(retry=True)` pending dalı `cancel_requested = 0` yapar; iptal
  işaretli iş pending'de sıkışmaz, sonraki `claim` alır.
- **H17**: `probability` sonlu (`math.isfinite`) ve ≥ 0; `cruise_speedup` sonlu
  ve > 0 (NaN/inf/0/negatif `ValueError`, yanlış tip `TypeError`).
- **H18**: `_jobs_where` içinde `search` LIKE kaçışı (`%`, `_`, `\` →
  `ESCAPE '\'`); `list_jobs`: `limit` (None değilse) ≥ 1 tam sayı, `offset` ≥ 0,
  `outcome ∈ JOB_OUTCOMES`, `order` (küçük harf duyarsız) `asc|desc` — aksi
  `ValueError`; `count_jobs` aynı `outcome` doğrulaması.
- **H52**: `_init_schema` önce yalnız `meta` tablosundan `schema_version` okur
  (tablo yoksa yeni DB). Bilinmeyen/gelecek sürüm **DDL çalıştırmadan**
  `ValueError` verir ve bağlantı kapanır. v1/v2 ise önce
  `<queue>.bak-<eski_sürüm>-<ts>` yedeği alınır (`Connection.backup`),
  sonra migration çalışır; `store.migration_note` (`"w6_queue/2 → w6_queue/3"`)
  ve `store.migration_backup_path` doldurulur (migration yoksa `None`).
- **H54/D3**: `cancel_running`, `cancel_job`, `request_cancel` (pending),
  `cancel_batch`, `_reclaim_expired` (iptal dalı) işlerde `worker_id = NULL`;
  `_job_brief`/`get_job`/`evaluation_inputs` bozuk JSON'da çökmez (bozuk
  `failure_reasons_json` → `[]`, bozuk/nesne olmayan `summary_json` → `None`
  ya da atlanır, `scenario_json` nesne değilse `{}`).
- **`engine/__init__.py`**: `__version__` (`importlib.metadata.version("evo-plane")`,
  hata olursa `"0.0.0"`), `env_queue_default()` (`EVO_QUEUE` yoksa
  `artifacts/w6_queue/queue.sqlite3`), `env_runs_default()` (`EVO_RUNS_DIR`
  yoksa `artifacts/w6_runs`).

### `tools.py` — yeni komutlar ve bayraklar

`--queue` varsayılanı `EVO_QUEUE` (yoksa `artifacts/w6_queue/queue.sqlite3`);
`--runs-root` varsayılanı `EVO_RUNS_DIR` (yoksa `artifacts/w6_runs`; `purge`
için ortam değişkeni yoksa `None` = koşum dizinlerine dokunulmaz). `--version`
→ `engine.tools <sürüm>`. Hatalar stderr'e `Hata: ...` + çıkış kodu 2. Tüm alt
komutlarda `--json` makine-okunur özet basar (insan çıktısı Türkçe kalır).

| Komut | Açıklama |
|-------|----------|
| `doctor [--queue Q] [--runs-root R] [--json]` | Python sürümü, jsbsim import + sürüm (yoksa Türkçe öneri), gerekli modüller (`engine, admin, runner_jsbsim, scenarios, metrics, orchestrator`), kuyruk dosyası (`PRAGMA integrity_check`, şema sürümü, parti/iş sayısı, `default_def`), `runs_root` yazılabilirliği + boş disk, 127.0.0.1:8765 portu, 9 sözleşme şeması + örnek JSON dosyaları. Çıkış: 0 tümü iyi (uyarılar olabilir), 1 kritik sorun, 2 kullanım hatası |
| `workers [--queue Q] [--stale-s 30] [--json]` | `list_workers` tablosu/JSON'u (`workers`, `total`, `stale_s`) |
| `jobs [--queue Q] [--status S] [--outcome O] [--batch B] [--search METIN] [--infra-failure 0\|1] [--reused 0\|1] [--limit 50] [--offset 0] [--order desc] [--json]` | `list_jobs` + `count_jobs` toplamı; geçersiz değer → rc 2 |
| `job cancel --id N [--dry-run\|--yes] [--json]` | `request_cancel`: pending→canceled, running→`cancel_requested`; uygun değilse rc 2; audit `job.cancel` |
| `job retry --id N [--dry-run\|--yes] [--json]` | `retry_job`: failed/canceled→pending; uygun değilse rc 2; audit `job.retry` |
| `batch cancel --id B [--dry-run\|--yes] [--json]` | `cancel_batch`; audit `batch.cancel` |
| `batch retry-failed --id B [--status failed\|canceled\|both] [--dry-run\|--yes] [--json]` | `retry_failed(batch_id, status)` (varsayılan `both`); audit `batch.retry-failed` |
| `batch delete --id B [--dry-run\|--yes] [--json]` | `delete_batch` (çalışan iş varsa rc 2); audit `batch.delete` |
| `batch notes --id B --notes METIN [--dry-run\|--yes] [--json]` | `set_batch_notes`; audit `batch.notes` |
| `audit [--queue Q] [--limit 50] [--action A] [--actor X] [--export FILE.csv\|FILE.json] [--older-than-days N --yes] [--json]` | Listeleme (`list_audit`), dışa aktarma (`.csv`/`.json`), budama (`prune_audit`; `--yes` zorunlu, dry-run yok, önce aday sayısı basılır, audit `audit.prune`) |
| `backup --queue Q --out DIR [--json]` | SQLite `Connection.backup` ile `DIR/queue-<YYYYmmdd-HHMMSS>.sqlite3` (WAL varsa checkpoint); boyut ve yol basılır; çıkış 0/2 |
| `vacuum --queue Q [--dry-run\|--yes] [--json]` | Önce/sonra dosya boyutu + `VACUUM` (WAL checkpoint); uygulamada audit `queue.vacuum` |
| `set-default-def --queue Q --autopilot-def FILE [--aircraft-def FILE] [--options JSON] [--dry-run\|--yes] [--json]` | `normalize_def_bundle(...)` + `store.set_default_def`; eksik dosya/bozuk JSON → rc 2; audit `default_def.set` |

Mutasyon komutları (`job`, `batch`, `vacuum`, `set-default-def`) `--dry-run`
(rapor, değişiklik/audit yok) ya da `--yes` (uygula) ister; ikisi birlikte ya
da hiçbiri → rc 2. Uygulanan mutasyonlar `audit` tablosuna aktör `"cli"` ile
yazılır. `enqueue-csv` / `enqueue-generate` `--json` çıktısı `canceled` alanını
da içerir; `--no-enqueue` artık `store.create_batch(..., enqueue=False)`
kullanır (ayrı `cancel_batch` yok). `purge_batches` dönüşüne `dir_errors`
eklendi (`rmtree` `OSError` → `{"path", "error"}`; döngü devam eder, CLI hata
sayısını basar). `purge_batches` / `prune_telemetry` `older_than_days` sonlu ve
≥ 0 değilse `ValueError` (NaN/inf diskteki tüm dosyaları silmez).
`prune_telemetry` kapsamı `.csv`, `.csv.gz` ve `.flight_result.json`.
`stats` insan çıktısı `infra_failures`, `oldest_pending_age_s`, `avg_max_g`,
`avg_wall_s`, `done_last_60s` alanlarını da basar; yükseltme yapılan kuyrukta
`Kuyruk <migration_note> yükseltildi (yedek: <yol>)` satırı görünür
(`--json` çıktısında `migration_note` alanı).

## Komut

```powershell
python -m engine.worker --queue artifacts\w6_queue\queue.sqlite3 ^
    --workers 5 --chunk 10 --poll 1.0 --lease 600 --retry-delay 5 ^
    --aging 3600 --retry-max-delay 300 --pool-mode auto ^
    --runs-dir artifacts\w6_runs --telemetry-mode failed --telemetry-gzip
```

| Bayrak | Anlam |
|--------|-------|
| `--workers N` | İşçi süreç sayısı (havuz boyutu; `pool_mode` ile nasıl kullanılacağı belirlenir) |
| `--chunk N` | Tek `claim`'de iş sayısı (parti başına ayrı koşulur) |
| `--poll S` / `--lease S` / `--retry-delay S` | Boş bekleme / lease süresi / başarısız işin ilk tekrar gecikmesi |
| `--retry-max-delay S` | Üstel geri çekilme üst sınırı sn (varsayılan 300; `<=0` → sınırsız). İş başına gecikme: `min(retry_max_delay_s, retry_delay_s * 2 ** (attempts - 1))` (`attempts` claim'de artırılmış deneme numarası: 1 → `retry_delay_s`; `retry_delay_s <= 0` → 0) |
| `--aging S` | Adalet/yaşlanma penceresi sn (varsayılan 3600): yaşlı iş her S saniyede +1 etkin öncelik kazanır; `<=0` → eski sıra (`priority DESC, id ASC`) |
| `--no-isolate` | Chunk-içi bisect retry kapalı (`isolate_runner_errors=False`): runner istisnası gruptaki tüm işleri yeniden dener (eski davranış) |
| `--pool-mode {auto,per_chunk,persistent}` | İşçi havuzu kipi (varsayılan `auto`: `workers > 1` → kalıcı havuz, `workers == 1` → süreç içi seri `Tier1Runner`; `persistent` → kalıcı havuz; `per_chunk` → eski `Tier1Runner(workers)`). Enjekte runner varken yok sayılır |
| `--runs-dir DIR` | Çıktı kökü (`runs/<batch_id>/summaries`, `telemetry`) |
| `--telemetry-mode {all,failed,first,none}` | Telemetri saklama kipi (varsayılan `none`): `all` hepsi, `failed` yalnız `outcome != full_success` (veya `infra_failure`) işler, `first` ilk `N` iş (mevcut dosyalar restart'ta korunur), `none` telemetri üretilmez. İptal edilen işin dosyası her kiplinde (`all` dâhil) silinir |
| `--telemetry-first N` | `first` kipinde saklanacak ilk iş sayısı (varsayılan 1) |
| `--telemetry-gzip` | Kalan telemetri `.csv` dosyalarını `.csv.gz` yapar, orijinali siler |
| `--telemetry` | Eski bayrak (100 Hz telemetri); verilirse `--telemetry-mode` ne olursa olsun kip `all` kabul edilir |
| `--telemetry-retention-days N` | Otomatik telemetri yaş temizliği: `runs_root/*/telemetry/` altında bu günden eski `.csv`/`.csv.gz`/`.flight_result.json` dosyalarını siler (varsayılan 0 = kapalı) |
| `--telemetry-retention-interval S` | Otomatik temizlik aralığı sn (varsayılan 3600; `<=0` yalnız başlangıçta bir kez) |
| `--heartbeat-interval S` | Uzun koşumda kalp atışı thread'i aralığı sn (varsayılan 10; `<=0` kapalı) |
| `--cancel-poll S` | Parça-içi iptal gözcüsü yoklama aralığı sn (varsayılan 1.0; `<=0` gözcü kapalı: iptal runner dönünce uygulanır) |
| `--once` | Kuyruk boşalınca çık (gecikmeli retry bekleyenleri bekler) |
| `--max-chunks N` / `--idle-exit S` | N parça sonra çık / S sn boşta kalınca çık (0 = kapalı) |
| `--worker-id ID` / `--quiet` | İşçi kimliği (varsayılan otomatik) / ilerleme satırlarını basma |

`run_worker` yeni parametreleri (hepsi varsayılanlı, geriye uyumlu):
`aging_s=3600.0`, `retry_max_delay_s=300.0`, `isolate_runner_errors=True`,
`pool_mode="auto"`; W6.3: `telemetry_retention_days=0.0`,
`telemetry_retention_interval_s=3600.0`, `cancel_poll_s=1.0`; geçersiz
`pool_mode` → `ValueError`. İşçi kaydının `info` alanına `aging_s`,
`retry_max_delay_s`, `isolate_runner_errors`, `pool_mode`,
`telemetry_retention_days`, `telemetry_retention_interval_s`, `cancel_poll_s`
yazılır. `run_worker` çıkışında (try/finally) runner'ın `close` metodu varsa
çağrılır.

## Davranış notları

- **Durumlar:** `pending → running → done | failed`; `pending → canceled`;
  `running → canceled` (kooperatif iptal); `failed | canceled → pending` (retry).
  `done` + `reused=1`: aynı fiziksel senaryo + aynı tanım paketi daha önce
  koşuldu → sonuç kopyalanır, uçuş yok.
- **Adalet/yaşlanma:** `claim` (varsayılan `aging_s=3600.0`) sıralaması
  `ORDER BY (priority + MAX(0.0, (? - created_at)) / ?) DESC, id ASC` (parametreler:
  `now`, `aging_s`); yani etkin öncelik
  `priority + max(0, now - created_at) / aging_s`. Düşük öncelikli yaşlı iş,
  yüksek öncelikli yeni işi yaşlandıkça geçebilir; eşit etkin öncelikte `id ASC`.
  `aging_s <= 0` eski davranışa döner (`priority DESC, id ASC`).
  `available_at <= now` ve `cancel_requested = 0` süzgeçleri aynıdır.
  `run_worker(..., aging_s=3600.0)` / CLI `--aging S` bu değeri `claim`'e geçirir.
- **Üstel geri çekilme:** Her işin retry gecikmesi worker'da iş başına
  hesaplanır: `min(retry_max_delay_s, retry_delay_s * 2 ** (attempts - 1))`.
  `attempts` = claim'de artırılmış deneme numarası (1 → `retry_delay_s`,
  2 → 2×, 3 → 4× …). `retry_delay_s <= 0` → 0; `retry_max_delay_s <= 0` →
  üst sınır yok (sınırsız). `store.fail(..., retry_delay_s=…)` imzası değişmez.
- **Chunk-içi bisect retry (zehir senaryo izolasyonu):** `isolate_runner_errors=True`
  (varsayılan) iken runner çağrısı `_run_isolated` ile sarılır; runner istisna
  fırlatırsa grup > 1 ise ikiye bölünüp yarılar özyinelemeli koşulur. Başarılı
  alt çağrıların özetleri normal işlenir (`complete`/telemetri); tekil senaryoda
  istisna `errors[scenario_id] = "<Tür>: <mesaj>"` olur ve o iş
  `fail(retry=True, retry_delay_s=<backoff>)` ile denenir (`error` metni
  `"runner hatası: <Tür>: <mesaj>"`). `_process_group` sonucundaki `error`
  alanı tekil hatalar varsa ilk hata metni, yoksa `None`. `--no-isolate`
  (`isolate_runner_errors=False`) eski davranıştır: grup istisnası gruptaki
  tüm işleri aynı kuralla yeniden dener.
- **Kalıcı işçi havuzu (`_PersistentPoolRunner`):** `multiprocessing.get_context(
  "spawn").Pool(processes=max(1, workers))` ilk `run()` çağrısında BİR KEZ
  (tembel) oluşturulur ve sonraki `run()` çağrılarında yeniden kullanılır;
  `run()` sonrası havuz açık kalır, `close(terminate=False)` → `close(); join()`
  (terminate=True → `terminate()` + `join()`), idempotent. Görevler
  `plan_batches` + `chunked(..., batch_size)` dilimleridir; her dilim
  `pool.apply_async(entry, (chunk, aircraft_xml_path, autopilot_def,
  telemetry_dir, use_twin_commands, cruise_speedup, cancel_dir, aircraft_def))`
  ile gönderilir (7. argüman `cancel_dir`, 8. argüman `aircraft_def`; ikisi de
  varsayılan `None`; 8. argümanı kabul etmeyen eski 7 parametreli girişlere
  imza bir kez okunarak eski 7'li biçim gönderilir) ve
  `async_result.get(timeout=timeout_s)` ile beklenir. `TimeoutError` ya da başka
  istisna → o dilimdeki senaryolar için `summarize(scenario, "failure", 0.0,
  infra_failure=True, infra_error=<kısa hata metni>)` (düşürülmüş özet:
  `failure`, `failure_reasons=[]`, `max_g=0.0`, `infra_failure=True`; W12.6);
  özet dönmeyen senaryolar da aynı bayrakla kapatılır; sonuçlar `scenario_id` ile
  eşlenip giriş sırasıyla döner. `entry`/`batch_size`/`timeout_s` verilmezse
  `runner_jsbsim.runner` içinden tembel çözülür (`worker_entry`,
  `DEFAULT_BATCH_SIZE=4`, `DEFAULT_TIMEOUT_S=120.0`). Porsiyon başına 4 senaryo
  (W12.4; önce 512 idi ve 21 senaryoluk dilim tek görevde 120 sn watchdog'a
  takılıyordu; `DEFAULT_BATCH_SIZE` `runner_jsbsim/runner.py`'deki tek kaynaktan gelir).
- **Kooperatif iptal:** `request_cancel` bekleyen işi hemen `canceled` yapar;
  çalışan işe `cancel_requested=1` koyar (`"cancel_requested"` döner). İşçi
  runner öncesi ve sonrası bu işareti kontrol eder, işi `cancel_running` ile
  `canceled` yapar (özet yazılmaz, `complete`/`fail` çağrılmaz; `jobs_canceled`
  sayılır, ilerleme satırında "… iptal" görünür). İptal edilen işin telemetri
  dosyası (`<safe_name(scenario_id)>.csv` / `.csv.gz`) `_discard_telemetry` ile
  HER kiplinde silinir (`telemetry_mode="all"` dâhil; runner öncesi iptalde
  önceki denemeden kalan dosya da silinir). Lease'i dolan `cancel_requested`
  iş `pending`'e değil `canceled`'a düşer
  (`error="kullanıcı isteğiyle iptal edildi (lease doldu)"`). `cancel_job`
  yalnız bekleyenleri iptal etmeye devam eder.
- **Parça-içi kooperatif iptal (W6.3):** `cancel_poll_s > 0` (varsayılan 1.0)
  iken `_process_group` `runs/<batch>/cancel` dizinini açar ve runner çağrısı
  boyunca daemon gözcü thread'i (`_worker_cancel_watch`, kendi
  `QueueStore(store.path, timeout_s=2.0)` bağlantısı) her `cancel_poll_s`
  saniyede aktif işler için `is_cancel_requested` sorar; istenmişse
  `<cancel_dir>/<safe_name(scenario_id)>.cancel` dosyasını atomik (tmp +
  `replace`) yazar. Runner'a `cancel_dir=` anahtar sözcüğü YALNIZ imzasında
  `cancel_dir` parametresi ya da `**kwargs` varsa geçirilir
  (`inspect.signature` ile bir kez). `runner_jsbsim.runner.worker_entry`
  (7. konumsal argüman; 8. argüman `aircraft_def`) ve
  `Tier1Runner.run(..., cancel_dir=None)` her
  senaryodan önce işareti `_cancel_name` (= `engine.worker.safe_name`) ile
  arar; işaretli senaryo uçuş koşulmadan atlanır (özet/telemetri yok, dönen
  listede yer almaz). Atlanan iş `is_cancel_requested` kontrolüyle `canceled`
  olur ve telemetrisi silinir; parça bitince `cancel` dizini (içerik + dizin)
  temizlenir. `cancel_poll_s <= 0` gözcüyü kapatır, `cancel_dir` runner'a
  geçilmez (eski davranış).
- **Kalp atışı:** her döngüde `workers` tablosuna yazılır; runner çağrısı
  sürerken daemon thread `touch_worker(worker_id, status="running",
  current_job="<batch_id>:N iş")` ile yalnız `heartbeat_at/status/current_job`
  günceller (sayaçlar korunur, thread hataları yutulur, chunk bitince join).
- **Otomatik telemetri yaş politikası (W6.3):** `telemetry_retention_days > 0`
  ise worker başlarken bir kez, ardından boş döngüde `clock()` ile
  `now - son_temizlik >= telemetry_retention_interval_s` oldukça
  `engine.tools.prune_telemetry(runs_root, older_than_days=days,
  dry_run=False, now=clock())` çağrılır. Silinen dosya varsa ilerleme satırı
  basılır: `telemetri saklama: N dosya silindi · X MB`. Hata worker'ı
  düşürmez (yutulur). `telemetry_retention_days <= 0` kapalıdır; `interval_s <= 0`
  yalnız başlangıçtaki taramayı yapar.
- **Altyapı hatası:** özet `infra_failure=True` taşıyorsa ya da (bayrağı
  taşımayan eski özetlerde) `outcome="failure"`, `failure_reasons=[]` ve
  `max_g=0.0` ise (watchdog/istisna düşmesi) iş yine `done` olur ama
  `infra_failure=1` + `error="altyapı hatası (watchdog/istisna düşmesi?)"`
  işaretlenir; `stats.infra_failures` sayar. W12.6: değerlendirme
  (`metrics.evaluate`, admin `/evaluation` SQL agregatları: `outcomes`,
  `weighted`, `max_g`, `breakdown` kovaları ve `done_summaries`) `infra_failure=1`
  satırları uçuş sonucu saymaz; `infra_failures` ve `counts.done` tüm `done`
  işleri sayar. `_PersistentPoolRunner` düşen dilimleri `infra_failure=True`
  + kısa `infra_error` ile kapatır (önceki sürümde `False` kalıyordu).
- **Lease:** her parça koşumundan hemen önce `renew_lease` ile uzatılır; motor
  çökerse lease'i dolan işler bir sonraki `claim`'de kurtarılır (deneme hakkı
  bittiyse `failed`).
- **Hata yolları:** runner istisnası → izolasyon açıkken (varsayılan) bisect ile
  yalnız başarısız senaryo(lar) iş başına backoff ile `fail(retry=True)`;
  kapalıyken parçadaki tüm işler aynı yolla denenir. Özet dönmeyen iş aynı yolla
  denenir; geçersiz `flight_summary` (ör. bilinmeyen `outcome`) retry'sız
  `failed` olur.
- **Tanım paketi (B1):** `{aircraft_def, autopilot_def, options}`; `options`
  `use_twin_commands` (varsayılan `true`) ve `cruise_speedup` (varsayılan `1.0`).
  `_process_group` `normalize_def_bundle(batch["def_bundle"])` içindeki
  `aircraft_def`'i YALNIZ `run` imzası `aircraft_def` parametresi ya da
  `**kwargs` kabul eden runner'a `aircraft_def=` anahtar sözcüğüyle geçirir
  (`_runner_accepts_param`; eski sahte runner imzaları bozulmaz, `_run_isolated`
  özyinelemeli bisect çağrılarına da aynı kwarg'ı taşır).
  `worker_entry` (8. konumsal argüman) ve `_PersistentPoolRunner` (havuz
  `apply_async` 8. argüman, sahte/özel 7 parametreli girişlerde eski 7'li
  biçim) bunu `Tier1Runner.run` → `run_flight(aircraft_def=...)` zinciriyle
  gerçek Tier-1 uçuşuna ulaştırır: `aircraft_def` verilmişse JSBSim paket-içi
  stok `f16` yerine tanım-bazlı parametrik varyant modeli
  (`export_f16_variant`: geometri/kütle/CG/iniş takımı + VLM aero ölçekleme +
  uygulanabilirse motor yaması; önbellek `EVO_VARIANT_CACHE` ya da
  `artifacts/w6_variants/<sha256>/`) yüklenir; işçi süreçleri aynı önbelleği
  paylaşır (atomik tmp→rename, yarış-güvenli). Varyantta toplam uçak kütlesi
  senaryo `mass_kg`'a eşitlenir: boş ağırlık JSBSim'den (`inertia/weight-lbs`,
  `load_ic` sonrası/`run_ic` öncesi; tanımın `mass.empty_kg` değeriyle
  çapraz kontrollü) okunur, yakıt `clamp(mass_kg·2.20462 − empty_lbs, 3000,
  12954)` ile tanklara yüklenir; tank tavanı/alt sınır kırpımı
  `aircraft_variant.mass` (`clamped`, `clamp`, `mass_actual_kg`,
  `mass_delta_kg`) alanında açıkça raporlanır, `mass_real_kg` gerçek toplam
  kütledir. Stok yol (`aircraft_def=None`) `DRY_LBS=17630 lb` sabitiyle
  değişmeden kalır. Export/şema/yükleme hatası
  stok `f16`'ya DÜŞMEZ: açık Türkçe `ValueError`/`RuntimeError` porsiyon
  hatası olarak yüzeye çıkar (izolasyon açıkken iş retry'a düşer). Ayrıntı:
  `runner_jsbsim/README.md` "Tanım-bazlı JSBSim modeli (B1)".
- **`wall_s`:** `flight_summary` duvar süresi taşımaz; iş kaydına yalnız tek
  işlik parçada (parça süresi) ya da özette sayısal `wall_s` varsa yazılır.
- **Telemetri dosya adı:** `telemetry/<safe_name(scenario_id)>.csv` (veya `.csv.gz`).
- **Denetim kaydı (`audit`):** `audit(id INTEGER PRIMARY KEY AUTOINCREMENT,
  at REAL NOT NULL, actor TEXT NOT NULL DEFAULT '', action TEXT NOT NULL,
  target TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '')`.
  `add_audit` satır kimliğini döndürür; `list_audit` en yeni önce
  (`at DESC, id DESC`) listeler, `action` ile süzülür, `limit` 1..500'dür
  (`< 1` → `ValueError`, `> 500` → 500'e kırpılır).
- Testler: `tests/test_queue_store.py` (31), `tests/test_store_w7.py` (17, W7
  store sözleşmesi), `tests/test_engine_tools.py` (12), `tests/test_tools_cli.py`
  (17, W7 doctor/operasyon/audit/backup/vacuum/ortam testleri),
  `tests/test_engine_worker.py` (45, sahte runner/havuz — gerçek uçuş/süreç
  yok), `tests/test_runner_cancel.py` (5, `worker_entry`/`Tier1Runner` iptal
  işaretleri; JSBSim monkeypatch). Ayrıntı: `docs/w6_queue_admin_report.md`,
  denetim: `docs/ux_audit_report.md` (H02, H04, H13, H14, H16, H17, H18, H20,
  H52, H54; G01, G02, G06, G07, G08, G11, G12).
