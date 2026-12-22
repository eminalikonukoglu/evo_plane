# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/) · Sürümleme: [SemVer](https://semver.org/)

## [Unreleased]

## [0.15.0] - 2026-12-22 (W6.3 — güvenlik ve ölçek: kullanıcı/rol/oturum + TLS, parça-içi kooperatif iptal, otomatik telemetri saklama, SQL agregasyonlu değerlendirme, batch_row + queue_job şemaları)

### Added
- **Panel kimlik doğrulama + roller + TLS:** yeni `admin/auth.py` (kullanıcı dosyası JSON; PBKDF2-HMAC-SHA256, varsayılan 200 000 iterasyon; HMAC-SHA256 imzalı `HttpOnly; SameSite=Strict` oturum çerezi, `session_hours=12`, stateless; `add_user/remove_user/set_user_role/list_users/verify_credentials/make_session_cookie/read_session_cookie/cookie_header/role_allows`; CLI `python -m admin.auth add-user|list-users|remove-user|set-role`). `admin/server.py`: auth modları `users|token|open` (açık/token davranışı aynen), `POST /api/login`, `POST /api/logout`, `GET /api/me`, tek tablo `_ROLE_POLICY` (`admin` hepsi; `operator` yazma uçları ama `POST /api/batches/<id>/delete` → 403; `viewer` salt-okunur GET), `users` modunda `X-Admin-Actor` yok sayılır (audit aktörü oturum kullanıcısı; `auth.login`/`auth.logout` kayıtları), `--users-file`, `--session-hours`, `--ssl-cert/--ssl-key` (TLS 1.2+, `Secure` çerez). `admin/assets.py`: giriş katmanı `#login-overlay` (`#login-user`, `#login-pass`, `#login-btn`, `#login-err`), `#who`/`#btn-logout`, rol duyarlı gizleme/disabled (`#ro-note`), 401'de oturum yenileme; users modunda HTML'e token gömülmez. Testler: yeni `tests/test_admin_auth.py` (20), `test_w6_e2e.py` +1 (users modu + roller + audit).
- **Parça-içi kooperatif iptal:** `runner_jsbsim/runner.py` `worker_entry(..., cancel_dir=None)` ve `Tier1Runner.run(..., cancel_dir=None)`; her senaryodan önce `<cancel_dir>/<safe_name(scenario_id)>.cancel` marker'ı varsa senaryo uçuş/telemetri/özet üretmeden atlanır (`_cancel_name` = `safe_name` kuralı). `engine/worker.py` `run_worker(..., cancel_poll_s=1.0)` / CLI `--cancel-poll`: `runs/<batch>/cancel` + iptal gözcüsü thread'i (`_worker_cancel_watch`, atomik marker yazımı), `cancel_dir` yalnız kabul eden runner'a geçir, parça sonunda dizin temizliği. Testler: yeni `tests/test_runner_cancel.py` (5), `test_engine_worker.py` 36 → 45.
- **Otomatik telemetri yaş politikası:** `run_worker(..., telemetry_retention_days=0.0, telemetry_retention_interval_s=3600.0)`; CLI `--telemetry-retention-days`, `--telemetry-retention-interval`; başlangıçta + boş döngüde aralıkla `engine.tools.prune_telemetry(runs_root, older_than_days=days, dry_run=False, now=clock())`; silinen dosya varsa `telemetri saklama: N dosya silindi · X MB`; hata worker'ı düşürmez.
- **SQL tarafı değerlendirme agregasyonu (250k satır sınırı kalktı):** `engine/store.py` `evaluation_aggregates` (counts/outcomes/infra_failures/crash/tailstrikes/max_g(min,max,mean,p99,count)/probability_mass/weighted), `breakdown_aggregates` (5 boyut, `admin/evaluation.py` kovalarıyla birebir), `done_summaries`, `scenario_map`, `failure_reason_counts` (JSON1 `json_extract`/`json_each`, `json_valid` korumalı; sıra sayı azalan, eşitlikte ilk görülme). `admin/server.py`: `_compute_evaluation` sayaç/outcome/weighted/max G/top_failure_reasons'ı SQL'den, `rows`'u `LIMIT/OFFSET` ile okur (`EVALUATION_MAX_ROWS` ve `_done_probabilities` kaldırıldı; offset sınırsız; senaryo haritası yalnız done özeti varsa okunur); `_api_breakdown` SQL kovalarından eski 10 alanlı yanıtı kurar; `_api_compare` `rows_limit=1`. Testler: yeni `tests/test_admin_sql_eval.py` (11), `test_queue_store.py` 23 → 31.
- **İki yeni donmuş sözleşme:** `contracts/schemas/batch_row.schema.json` (18 zorunlu metin kolon, `additionalProperties: false`) + `batch_row.example.json`; `contracts/schemas/queue_job.schema.json` (24 zorunlu çekirdek alan + 5 opsiyonel `get_job` alanı) + `queue_job.example.json`; `contracts/README.md` tablo + sürüm geçmişi; `tests/test_contracts.py` `EXPECTED_STEMS` 7 → 9 (18 → 22 test), yeni `tests/test_w63_contracts.py` (13 test). Çekirdek 7 sözleşmenin içeriği/sürümü değişmedi.
- **Demo:** `scripts/w63_demo.py` — users modu panel (admin + viewer), gerçek uçuşlu parça-içi iptal, otomatik telemetri saklama ve 30 000 işlik sentetik partide `/evaluation` + `/breakdown` ölçümü.

### Changed
- **Gerçek uçuşlu W6.3 demosu:** `python scripts/w63_demo.py --flights 4 --big-batch 30000 --queue artifacts/w63_demo_run2/queue.sqlite3 --runs-dir artifacts/w63_demo_run2/runs` → BAŞARILI: users modu (oturumsuz 401, yanlış parola 401, admin girişi 200, viewer GET 200 / POST 403, sahte `X-Admin-Actor` yok sayıldı); tek motor `--workers 1 --chunk 4 --cancel-poll 0.5 --telemetry-mode all` (gerçek JSBSim): iş #4 `running` iken iptal istendi → `cancel_requested`; sonuç 3 done (full_success) + 1 canceled, 0 failed (parça 23,3 sn); iptal edilen işin telemetrisi 404, done iş 76 001 satır (dönen 497); `cancel` dizini temiz; 3 gün eski sahte telemetri worker başlangıcında silindi ("1 dosya silindi · 0.002 MB"); 30 000 iş 4,30 sn'de üretildi, `/evaluation?rows_limit=5` 333,8 ms (5/30000, truncated; son sayfa `rows_offset=29995` 5 satır, truncated=false), `/breakdown` 1 358,2 ms; audit: auth.login(admin-user, viewer-user), batch.generate(admin-user), job.cancel(admin-user, iş #4). Headless Edge ile giriş katmanı, admin dashboard (audit kartı) ve değerlendirme ekran görüntüleri doğrulandı.
- **Test paketi 429 → 500** (+71: admin_auth +20, admin_sql_eval +11, contracts +4, w63_contracts +13, queue_store +8, engine_worker +9, runner_cancel +5, w6_e2e +1); `ruff check .` temiz; kuyruk şeması `w6_queue/3` kaldı. Sürüm 0.15.0 (`pyproject.toml`, `CITATION.cff`); `plan.md` §18 + Durum/KALAN; README W6 bölümü + sözleşme tablosu; `docs/w6_queue_admin_report.md` §13; `admin/README.md`, `engine/README.md`, `contracts/README.md` güncel.

## [0.14.0] - 2026-12-22 (W6.2 — ölçek, adalet, dayanıklılık: kalıcı işçi havuzu, yaşlanan öncelik, exponential backoff, bisect izolasyon, denetim kaydı, sunucu taraflı sayfalama, prune-telemetry, probability faz ağırlığı)

### Added
- **Kuyruk şeması `w6_queue/3` + denetim kaydı (`engine/store.py`):** `audit(id, at, actor, action, target, detail)` tablosu; `w6_queue/1` ve `w6_queue/2` dosyaları açılışta otomatik yükseltilir. Yeni metotlar: `add_audit`, `list_audit` (en yeni önce; limit <1 → `ValueError`, >500 → 500), `count_jobs` (`list_jobs` ile aynı süzgeç). **Adalet:** `claim(..., aging_s=3600.0)` → `(priority + MAX(0, now−created_at)/aging_s) DESC, id ASC` (yaşlı iş her saat +1 etkin öncelik; `aging_s<=0` eski sıra). Testler 18 → 23.
- **Motor işçisi (`engine/worker.py`):** **kalıcı işçi havuzu** `_PersistentPoolRunner` (tek `spawn` Pool ilk `run()`'da kurulur, sonraki parçalarda yeniden kullanılır; `--pool-mode auto|per_chunk|persistent`, `auto`: `workers>1` iken kalıcı, workers=1'de `Tier1Runner` süreç içi; timeout/istisna → dilim düşürülmüş `failure` özeti); **exponential backoff** (`--retry-max-delay`, varsayılan 300; `min(tavan, retry_delay × 2^(deneme−1))`); **chunk-içi bisect retry** (`isolate_runner_errors=True` / `--no-isolate`; zehir senaryo izole edilir, diğer işler tamamlanır); **iptal edilen işin telemetrisi her modda silinir**; `--aging`. Testler 20 → 36.
- **Yönetim paneli API (`admin/server.py`):** `GET /api/batches/<id>/evaluation` sayfalı `rows` (`rows_limit` 500 varsayılan, 1..5000; `rows_offset`; `rows_total`, `rows_truncated`; agregatlar tüm işler üzerinden aynı); YENİ `GET /api/batches/<id>/jobs?status=&outcome=&search=&limit=&offset=&order=` (sunucu taraflı filtre + sayfalama, `total`); `GET /api/jobs` yanıtına `total`; **denetim kaydı** tüm mutasyon uçlarında (`batch.generate/import/retry-failed/cancel/delete`, `job.retry/cancel`, `queue.retry-failed`; aktör `X-Admin-Actor` ya da `admin`) + `GET /api/audit?limit=` + `GET /api/state.audit`. Testler 19 → 29.
- **Panel arayüzü (`admin/assets.py`):** Değerlendirme tablosu sunucu taraflı filtre/arama + sayfalama (`#e-prev`/`#e-page-info`/`#e-next`, "başlangıç–bitiş / toplam iş", offset koruma, 250 ms debounce); Panel'e **"Son işlemler"** kartı (`#audit-table`); Kuyruk `x / total iş`.
- **Senaryo partisi + araçlar (`scenarios/batch.py`, `engine/tools.py`):** `probability` artık otomatik çizilen başlangıç fazının ağırlığını içerir (eksen ağırlıkları × P(tür) × P(faz|tür); açık `onset_phases` listesinde toplam 1; otomatik çizimde varsayılan eksenlerde ≈0,413 — her hücreye tek faz çekilir, beklenen katkı Σ P²); CSV formül enjeksiyonu kaçışı (`label`/`notes` `= + - @ \t \r` → başa `'`, içe aktarımda simetrik çözüm); `engine.tools prune-telemetry --runs-root DIR [--older-than-days 7] (--dry-run|--yes)` (yaş bazlı telemetri dosyası temizliği, `runs_root` güvenlik kontrolü). Testler: scenario_batch 11 → 13, engine_tools 10 → 12.
- **E2E/demo:** `tests/test_w6_e2e.py` 3 → 4 (sayfalı evaluation + `/api/batches/<id>/jobs` + audit + `pool_mode`); `scripts/w6_demo.py` `--pool-mode` bayrağı.

### Changed
- **Gerçek uçuşlu W6.2 demosu (kalıcı havuz):** `scripts/w6_demo.py --flights 4 --engines 1 --workers-per-engine 2 --chunk 2 --pool-mode persistent --telemetry-mode all` → 4/4 done, 0 hata, max G p99 4.443, telemetri 76.001 → 497 satır; motor logu: parça #1 13,1 sn, parça #2 8,3 sn (havuz yeniden kullanımı). `--pool-mode per_chunk` karşılaştırması: parça #2 11,8 sn (tek örneklem; yön göstergesi). Gerçek `artifacts/w6_queue` kuyruğu v2→v3 migrate edildi (10 done korunur). Panelde 120 işlik "Pager demosu" + "Audit demo" partileriyle sayfalama (1–100 / 120 → 101–120 / 120) ve denetim kaydı (batch.generate/retry-failed/cancel; `demo-ajan` aktörü) headless Edge ile doğrulandı.
- Test paketi **393 → 429** (+36); `ruff check .` temiz; sözleşme şemaları değişmedi. Sürüm 0.14.0 (`pyproject.toml`, `CITATION.cff`); `plan.md` §17 W6.2 + KALAN; README W6 bölümü; `docs/w6_queue_admin_report.md` §12 (+ §2/§9 olasılık ifadeleri düzeltildi); `engine/README.md`, `admin/README.md`, `scenarios/README.md` ajanlarca güncellendi.

## [0.13.0] - 2026-12-21 (W6.1 — sertleştirme: heartbeat, kooperatif iptal, telemetri politikası, altyapı hatası, panelden tanım seçimi + kırılım/karşılaştırma + CLI araçları)

### Added
- **Kuyruk şeması `w6_queue/2` + otomatik migration (`engine/store.py`):** `jobs.cancel_requested`, `jobs.infra_failure`; `w6_queue/1` dosyaları açılışta `ALTER TABLE` ile yükseltilir (bilinmeyen sürüm açık hata). Yeni metotlar: `request_cancel` (pending → `canceled`; running → `cancel_requested`), `cancel_running`, `is_cancel_requested`, `touch_worker` (yalnız kalp atışı/durum/güncel iş), `complete(..., infra_failure=)`; `claim` iptal istenmiş işleri almaz, süresi dolan lease'li iptal istekleri `canceled`a düşer; `stats["infra_failures"]`; `list_jobs`/`get_job` yeni alanlar. Testler 11 → 18.
- **Motor işçisi (`engine/worker.py`):** chunk koşumu sırasında daemon **heartbeat** thread'i (`--heartbeat-interval`, varsayılan 10 sn; 30 sn'yi aşan koşuda motor artık "ölü" görünmez), **kooperatif iptal** (runner öncesi/sonrası kontrol; `jobs_canceled`), **telemetri politikası** `--telemetry-mode {all,failed,first,none}` + `--telemetry-first N` + `--telemetry-gzip` (eski `--telemetry` = all), **altyapı hatası tespiti** (outcome failure + failure_reasons boş + max_g 0 → `infra_failure` bayrağı + `error` notu). Testler 10 → 20.
- **Yönetim paneli API (`admin/server.py`, yeni `admin/evaluation.py`):** `--defs-root` (varsayılan `artifacts`) ile **tanım paketi keşfi** (`*_run/autopilot_def.json` + `aircraft_def.json`; `/api/defaults.def_presets`, ilk eleman `__default__`); `generate`/`import` gövdesinde `def_key` ve `options_override` (`use_twin_commands`, `cruise_speedup`); `POST /api/jobs/<id>/cancel` running işte `cancel_requested` döner; telemetri ucu `.csv` + `.csv.gz` okur; `/evaluation` yanıtına `infra_failures` ve `weighted` (olasılık ağırlıklı oranlar) eklendi; yeni `GET /api/batches/<id>/breakdown` (rüzgâr hızı/yön, kütle, arıza türü, başlangıç fazı kovalarında başarı + ağırlıklı oran) ve `GET /api/compare?a=&b=` (A/B + `deltas`). Testler 9 → 19 (+ yeni `tests/test_admin_evaluation.py` 15).
- **Panel arayüzü (`admin/assets.py`):** Senaryo Listesi'nde tanım paketi seçici + `options` alanları; Değerlendirme'de ağırlıklı metrik kartı, "Altyapı şüpheli" kartı, kırılım tabloları, parti karşılaştırma; Kuyruk/Değerlendirme'de çalışan iş için "iptal iste", `iptal istendi`/`altyapı?` rozetleri.
- **Panelsiz kuyruk araçları (`engine/tools.py`):** `python -m engine.tools stats|enqueue-csv|enqueue-generate|purge` (`--dry-run`/`--yes`, `runs_root` güvenliği, `--autopilot-def/--aircraft-def/--use-twin-commands/--cruise-speedup`). 10 test.
- **Uçtan uca test + demo betiği:** `tests/test_w6_e2e.py` (3 test: iki worker aynı kuyruktan, CSV yeniden içe aktarımda 9/9 reuse, durum/iş/telemetri) ve `scripts/w6_demo.py` (gerçek uçuşlu duman demosu: panel thread + paralel motor süreçleri; `--flights/--engines/--telemetry-mode`).

### Changed
- **Gerçek uçuşlu W6.1 demosu (`scripts/w6_demo.py --flights 4 --engines 2 --telemetry-mode all`):** 2 motor süreci aynı kuyruktan 4 senaryoyu koştu (çıkış kodları 0/0), 4/4 done, 0 hata, tam başarı %100, max G p99 4.443 (ort. 4.236), telemetri 76.001 satır → panelde 497 satır (stride 153). Önceki 10 işlik demo kuyruğu (`artifacts/w6_queue`, v1) `w6_queue/2`ye otomatik migrate edildi (10 done korunur). Ek entegrasyon kontrolü: `--telemetry-mode failed` yalnız başarısız işlerin, `first` yalnız ilk N işin dosyasını tutar; `.csv.gz` panelce okunur (200, `compressed: true`).
- Test paketi **338 → 393** (admin_server +10, admin_evaluation 15, queue_store +7, engine_worker +10, engine_tools 10, w6_e2e 3); `ruff check .` temiz. Sözleşme şemaları değişmedi. Sürüm 0.13.0 (`pyproject.toml`, `CITATION.cff`); `plan.md` §16 W6.1; README W6 bölümü güncel; `admin/README.md`, `engine/README.md` güncel; `docs/w6_queue_admin_report.md` §11 eklendi.
- Panel ekran görüntüleri (headless Edge, gerçek kuyruk): tanım seçici (w5_chain gen0–gen4 paketleri keşfedildi), değerlendirme (ağırlıklı metrik, kırılım tabloları), karşılaştırma (A/B fark tablosu), iş detayı + telemetri grafiği doğrulandı.

## [0.12.0] - 2026-12-21 (W6 dalgası — tek kuyruk + motor işçisi + yönetim paneli + senaryo CSV motoru)

### Added
- **Senaryo partisi + CSV (`scenarios/batch.py`):** eksenlerden parametrik tam çarpım (`factorial`) ya da ağırlıklı örneklem (`weighted`); eksenler: `speeds_kt`, `directions_deg`, `mass_fractions`, `cg_offsets_m`, `failure_types`, `severities`, `onset_phases` (boş = tohumlu otomatik çizim). Varsayılan eksenler mevcut 1500 köşelik grid ile **birebir aynı** senaryoları üretir; her satırda `probability` (eksen ağırlıklarının çarpımı); güvenlik sınırı 200.000 satır. CSV sözleşmesi `CSV_COLUMNS` (18 kolon; zorunlu: `wind_speed_kt`, `wind_direction_deg`, `mass_kg`, `failure_type`), `rows_to_csv`/`csv_bytes` (UTF-8 BOM, birebir tur), `parse_csv` (satır bazlı hata listesi, varsayılan türetimler, `jsonschema` ile `scenario.schema.json` doğrulaması). CLI: `python -m scenarios.batch` (`--preset full|small`, eksen bayrakları, `--out`, `--check`, `--mode weighted --count N`). 11 test.
- **Tek kuyruk (`engine/store.py`, SQLite WAL, şema `w6_queue/1`):** `meta`, `batches`, `jobs`, `workers`; atomik `claim` (öncelik + id, `attempts+1`, lease token/süre), süresi dolan lease kurtarma (pending ya da failed), `renew_lease`, `complete`, `fail` (gecikmeli retry), `retry_job`/`retry_failed`, `cancel_job`/`cancel_batch`, `delete_batch` (running engeli), reuse (`scenario_hash + def_hash` → done sonucu kopyalanır), `max_attempts`, `stats`/`list_batches`/`list_jobs`/`evaluation_inputs`. 11 test.
- **Motor işçisi (`engine/worker.py`):** `python -m engine.worker --workers 5 --chunk 10 --poll 1.0 --lease 600 --telemetry` — kuyruktan partiye göre gruplayıp iş çeker, `Tier1Runner` ile koşar, `runs/<batch_id>/summaries/<scenario_id>.json` (+ `telemetry/<scenario_id>.csv`) yazar, `complete`/`fail` işler; `--once`, `--max-chunks`, `--idle-exit`, `--worker-id`; işçi kalp atışı; runner istisnası/eksik özet → retry, geçersiz özet → retry'sız failed. 10 test (sahte runner).
- **Yönetim paneli (`admin/server.py` + `admin/assets.py`, `python -m admin.server --queue … --port 8765`):** motor süreçlerinden **ayrı** `ThreadingHTTPServer` + tek sayfa HTML (harici bağımlılık yok): **Panel** (sayaçlar, işçiler, partiler), **Senaryo Listesi** (eksen formu, presetler, canlı kombinasyon/süre tahmini, CSV indir, üret + kuyruğa ekle, CSV yükle + hata raporu), **Değerlendirme** (`metrics.evaluate` özeti, RCA, başarısızlık sebepleri, outcome dağılımı, filtrelenebilir tablo, iş detayı + telemetri grafiği: İrtifa/AGL/Hız/nz), **Kuyruk** (filtre, retry/cancel, detay). API: `/api/state`, `/api/defaults`, `/api/batches/estimate`, `/api/csv/export`, `/api/batches/generate`, `/api/batches/import`, `/api/batches/<id>/{csv,evaluation,retry-failed,cancel,delete}`, `/api/jobs[…]`, `/api/jobs/<id>[/telemetry|/retry|/cancel]`, `/api/queue/retry-failed`. Varsayılan `127.0.0.1`; `--token` (X-Admin-Token / ?token=), 32 MB gövde sınırı, telemetri yolunda `safe_name`; hash yönlendirme (`#tab=eval&batch=…&job=…`). 9 test (gerçek HTTP).

### Changed
- **Uçtan uca gerçek demo (2026-12-21, varsayılan tanım paketi `def_hash 8797ba1c55fe…`):** panel API'siyle üretilmiş parti (6 senaryo: hız {0, 20, 40} kt × yön 90° × MTOW × arıza {none, engine}) + CSV dışa aktarılıp içe aktarılan parti (4 senaryo: hız {10, 30} kt × {none, flap_gear}); aynı kuyruğa iki motor (`demo-engine-A`: workers 2 / chunk 3, `demo-engine-B`: workers 1 / chunk 2; `--telemetry --idle-exit 6`). Sonuç: **10/10 done, 0 hata**; A 6 iş / 2 parça (15,5 + 15,9 sn), B 4 iş / 2 parça (15,8 + 15,8 sn); tam başarı %100 (6/6 ve 4/4), max G p99 4.443 / 4.601; telemetri 76.001 satır → panelde 497 satır (stride 153). Bu bir evrim/başarı iddiası değil, boru hattı kanıtıdır (ayrıntı: `docs/w6_queue_admin_report.md`).
- Test paketi **297 → 338** (batch 11 + store 11 + worker 10 + admin 9); `ruff check .` temiz. Sözleşme şemaları değişmedi; `contracts/OWNERSHIP.toml` A1 satırına `engine/*`, `admin/*`; `pyproject.toml` paket listesine `engine*`, `admin*`; sürüm 0.12.0 (`pyproject.toml`, `CITATION.cff`); `plan.md` §14.2 klasör haritası + §15 W6; README W6 bölümü ve komutları.

## [0.11.0] - 2026-12-21 (W5 dalgası — 3B Morfoloji Stüdyosu + tanım birikimi + zincir 7)

### Added
- **W5 — `airframe/morphology.py` (3B morfoloji + AeroSandbox):** genler (NACA 4-haneli m, p, t; taper λ; uç burulma — dihedral sabit 2°), `layout_from_geometry` (gerçek uçak yerleşimi: kök/uç kord, MAC, y_MAC, CG, yatay kuyruk `S_h = 0.26·S·(V_H/0.72)`, fin), `tessellate` → **997 düğüm / 890 dörtgen sabit topolojili yoğun quad ağ** (kanat 9 durak × 25 halka, yatay kuyruk 5×17, fin 4×17, gövde 17×14, kanopi 6×7, lüle; 12 bölge). Gerçek **AeroSandbox VLM** (480 panel = 5 yüzey × 12×8; trim CL = 0.35 sekant; `ΔCp = F_n/(q·A)` panel yükü; yoğun ağ → en yakın collocation eşlemesi; 8 tohum × 44 adım VLM akış çizgileri). **NeuralFoil** airfoil değerlendirmesi (65 hücum açısı; Re = 8×10⁶, M = 0.30, n_crit = 9.0). Optimizasyon turları: **Nelder-Mead** airfoil (m∈[0, 0.06], p∈[0.25, 0.55], t∈[0.08, 0.14]; hedef CL'de L/D maks) + **Powell** planform (kanat-yalnız VLM 8×5 trim CDi + μ·eğilme; `J = CDi_wing + μ·bend`, μ = 0.0013; tur başına güven kutusu ±0.10 λ / ±1.2° burulma). Sidecar `morph_gNNN.json` (`w5_morphology/1`, kanonik sha256). CLI: `python -m airframe.morphology --from-run … --out-dir artifacts/w5_morph`. 7 test (`tests/test_morphology.py`).
- **W5 — `timelapse/showcase.py` + `timelapse/showcase_assets.py` (3B Morfoloji Stüdyosu vitrini; stdlib + vanilla JS):** A9 oynatıcı HTML'ine 5. bölüm enjekte edilir: Canvas2D painter sıralı perspektif 3B görüntüleyici (**Yüzey / Basınç ΔCp / Akış / Tel kafes**; orbit, zoom, pan, 4 ön ayar görünüm, önceki nesil hayaleti, düğüm-enterpolasyonlu **morph oynatma**); planform evrimi (üstten, ölçekli), airfoil kesiti evrimi (NACA 4-haneli, kamber çizgisi, t ölçüsü), NeuralFoil L/D eğrisi, planform J/CDi eğrisi, 19 sütunlu nesil tablosu, seçili nesil gen/aero kartı ve gen 0'a göre değişim okları; ΔCp için "panel yükü — yüzey basıncı değil" notu ve gövde şablonu sınırı açıkça yazılır. 9 test (`tests/test_showcase.py`). Çıktı: `artifacts/preview_w5/index.html` (610 KB; 5 nesil, 180 NeuralFoil + 344 planform değerlendirmesi).
- **Tanım birikimi (`orchestrator/run0.py`):** her koşum köküne `aircraft_def.json` + `autopilot_def.json` izi yazılır (snapshot paketi `gen_NNN/` dışında; manifest 4 dosya kalır). `evolve_generation` tabanı kaynak şampiyon paketin koşum dizinindeki izden okur (`_load_source_aircraft_def` / `_load_source_autopilot_def`); iz yoksa eski davranış (example()/DEFAULT), bozuk iz açık hata. `evolution_diff.json`/özet `evolution_base` bloğu taşır. 2 yeni test (`tests/test_evolve_generation.py`).

### Changed
- **Zincir 7 (`run-gens --n 5 --count 20 --seed 43 --root artifacts/w5_chain`, 423,33 sn, 0 hata):** gen_000 %35 → gen_001 %80 → gen_002 **%90** → gen_003 %90 → gen_004 %80; şampiyon gen_002 (skor 0,4250), plateau ile durdu (gen_002→gen_004 net iyileşme 0). Geometri artık birikir: gen1 14.0 m / 29.64 m², gen2–4 14.0 m / 29.60 m² (zincir 6'da gen3–4 9.96 m / 27.87 m²'ye düşüyordu); `fw_throttle_kp` 0.40 → 0.44 → 0.484 → 0.50336 → 0.50551. Zincir 6 verisi (`artifacts/gen0..4_run`) değiştirilmedi.
- **W5 morfoloji serisi (zincir 7 geometrisiyle, `artifacts/w5_morph`):** airfoil NACA 0012 → NACA 1208 → NACA 1308; L/D_af 62.80 → 78.43 → 78.60 (sonra plato); planform λ 1.000 → 0.900 → 0.801 → 0.701 → 0.601, burulma 0 → −3.34° → −2.70°; J (kanat-yalnız trim CDi + μ·bend) 0.011662 → 0.006588 (−%43.5; gen1→gen4 aynı geometride −%4.6). Tam uçak VLM: CDi 0.01036 → 0.00574, L/D toplam 22.00 → 34.40 (+%56.4; gen1→gen4 −%1.9 — kuyruk etkileşimi sınırı). 14.0 m açıklık limit kutusunun üst sınırı.
- Test paketi **281 → 297** (morphology 7 + showcase 9); repo geneli ruff temiz. Sözleşmeler değişmedi (`contracts/` dokunulmadı). Sürüm 0.11.0 (`pyproject.toml`, `CITATION.cff`).
- README/plan/`timelapse/README.md` W5 durumuyla güncellendi; kanıt raporu `docs/w5_morphology_report.md`.

### Fixed (yeni W5 kodu — yayın öncesi yakalandı)
- Yoğun ağ uç kapağı dörtgenleri (kanat/yatay kuyruk/dikey kuyruk): hatalı eşleme (son hücre dejenere, uçta boşluk) doğru çift eşlemeyle düzeltildi; uç kapağı dörtgenleri artık kapanır (testli).
- `bend_index` trapez sayısal integrali yerine kapalı form → `bend_index(1.0) == 1.0` tam.
- Vitrin eğrileri: payload'daki kümülatif turlar her nesilde tekrar sayılıyordu (447/889 yerine 180/344); morph yüzdesi tek saat (`clockNow()`) + [0, 1] kırpma ile taşmaz.

## [0.10.0] - 2026-12-21 (W4 dalgası — dürüst telemetri + RCA→gövde döngüsü + ikiz hız yasası + Tier-2 spike + zincir 5/6)

### Added
- **A10 — `flight_summary` şema 1.2.0:** `failure_reasons` enum'una üç kanonik etiket (`no_touchdown_float`, `goaround_abort`, `shear_energy_unmanaged`) ve opsiyonel `touchdown{agl_ft,sink_ms,vc_kt,timestamp}` bloğu; 48 yeni test (226→274); CI fresh-clone import dumanı; kanıt-tier `tests/data/proof/`; teslim notu `docs/w4_a10_delivery.md`.
- **A7 — RCA kuralları 6–9:** `flare_speed_law`, `approach_energy_excess`, `lateral_energy_mgmt`, `shear_energy_mgmt`, `heavy_shear_crash`; ACTION_TABLE 16→28 aksiyon / 11 etiket (`metrics/engine.py`, `metrics/actions.py`).
- **A2 — RCA→gövde tam döngüsü:** `AirframeDesigner.optimize` gerçek (RCA ağırlığı → `optimizer.optimize_wing`; boş RCA'da uyumluluk yolu); K2: `_G_LIMIT` lazy import (tek kaynak `metrics.strategy.MAX_G_LIMIT`); `airframe/evolve.py` ACTION_TARGET_MAP 18 ayrık hedef.
- **A6 — Tier-2 gerçek koşum spike'ı:** `px4_sitl/{container_boot,mavlink_capture,_lazy,sitl}.py` (pymavlink lazy, `pyproject` `[sim]` extra); PX4 v1.18.0 + JSBSim konteyner boot 2,94 sn, **53.804 MAVLink çerçevesi / 90,02 sn / 0 parse hatası**, temiz kapanış RC=0 (`artifacts/a6_tier2_spike/`).
- `px4_twin/channel_map.py`: `_REFERENCE_GAIN_KEYS` istisnası — `fw_approach_speed_kt` kt referansıdır, kanal sürücüsü değildir (FAZLA üretmez).
- Paket/CI: `CITATION.cff`, `CODEOWNERS`, form tabanlı issue şablonları, sürüm notu kategorileri; CI Python 3.11/3.12/3.13 matrisi, salt-okunur token izni, eski koşuların iptali; paket üst verisi (anahtar kelimeler, sınıflandırıcılar, proje bağlantıları); `docs/engineering/{gradient_evolution,flare_touchdown}.md`.

### Changed
- **A4 — dürüst telemetri:** AGL>100 ft max-G muafiyeti kaldırıldı (dürüst `max_g` 100 Hz CSV kafesinden `g_acc`), `_touchdown_step()` üç koşullu temas algılama, `NEW_FAILURE_REASONS` kanonik + `touchdown` bloğu + iç `dive_vc_kt`. Batarya OVERALL PASS (CSV↔özet G farkı 0, determinizm sha eşit; `artifacts/a4_w4/`).
- **Zincir 6 (onarım sonrası, `run-gens --n 5 --count 20 --seed 43`, 412,87 sn, 0 hata):** gen_000 %35 → gen_001 %80 → gen_002 %85 → gen_003 **%90** → gen_004 %80; şampiyon gen_003 (skor 0,4250); tur başına uygulanan aksiyon 9/5/5/2; evrilmiş nesillerde crash 0 (zincir 5'te 66/80'di). Aynı-tohum aksiyonsuz taban kontrolü (`run-gen0 --seed {44..47}`): %40/%30/%35/%25 (26/80 = %32,5) → evrim katkısı +40…+55 puan (evrilmiş 67/80 = %83,75). Timelapse: `artifacts/preview_final/index.html` (5 nesil, 4 panel gerçek).
- README: canlı demo bağlantısı, mermaid akış şeması ve ölçülen sonuçlarla **Mevcut Durum** bölümü (hedefler ile ölçümler ayrıldı); gradyan ve flare bölümleri `docs/engineering/` altına taşındı.

### Fixed
- **A5 ikiz hız yasası devre dışı (`_VC_LAW_ENABLED=False`, `9e20afb`):** zincir 5'te twin'li nesillerin 66/80 crash'inin kök nedeni — faz ≥4'te `agl>150 ft` burun-yukarı bleed ve `agl<150 ft` burun-aşağı glide; gaz PI'ı eski faz hız hedefinde kaldığından yasa uçağı yavaşlatamıyor, yalnız süzülmeyi dikleştirip temas batışını derinleştiriyordu (temas 232–266 kt, batış 4,0–11,3 m/s). Anahtar kapalıyken davranış W3-C twin'dir; yasa gaz hedefi uyumu + kapı-altı terim düzeltmesiyle yeniden açılacak.
- **Zincir 5 (ilk W4 ölçümü, başarısız):** gen_000 %35; gen_001–004 %15/%15/%25/%10, 66/80 crash; şampiyon gen_000 (%35); arşiv `artifacts/arch_chain5/`. W4 ölçüt değerlendirmesi: aksiyon ✓, CSV↔G ✓, Tier-2 telemetri ✓, zincir ortalaması ≥%80 KISMEN (tüm nesiller %74,0; evrilmiş 4 nesil %83,75) — `docs/w4_closing_report.md`.
- **0.9.1 sonuç yorumu düzeltildi:** zincir 4'te dört evrim turunda da 0 aksiyon uygulandı, gövde ve kazançlar değişmedi. Başarı oranı ve şampiyon skorundaki artış, nesil başına farklı senaryo tohumlarından gelir; evrim kanıtı değildir.
- 7 bayat test-pini (11 etiket, 28 satır / 18 hedef, 12 harita, 29 vaka); README'de bozuk durum rozeti ve GitHub'da oynatılmayan video etiketi; `SECURITY.md` desteklenen sürüm tablosu (0.4.x → 0.9.x).

## [0.9.1] - 2026-12-18 (bağlantı kapanış dalgası — 3 ajan + koordinatör)

### Added — Faz 3 bağlantı zinciri kapatıldı
- **A2 (W3-A) + koordinatör:** **Gerçek VLM mesh zinciri** — `airframe/mesh_export.py` (`export_aircraft_mesh`: kanat istasyon düğümleri AeroSandbox `WingXSec` ile birebir, ≤1e-6 m) + `run0._generation_mesh` devri; **yer tutucu dönemi kapandı**: `aircraft_mesh.json` artık 28 nokta/38 kesim gerçek wireframe, açıklık gen0 ±4,98 → gen1 ±7,0 m (%40,6) mesh'te görünür (`b319cbf`).
- **A4 (W3-C):** **Varyant-adaptif flare + ikiz yetki devri** — zincir 3'ün kök nedeni iki katmandı: (1) gerçek modda ikiz tabanın flare komutlarını EZİYORDU (flare penceresinde elevator+rölanti gazı tabana devredilir; yatay/süruptör ikizde kalır), (2) dar kapı (>2,2 m/s) yumuşak varyantları kapsamıyordu → AGl-birincil iki katman (eşiksiz girişte latch + balloon'da rearm). Şema v1.1.0 tüketimi: `descent` gerçek faz, `payload.margin_kg` doğrulama (çift-sayım ölçülerek reddedildi) (`99db424`).
- **A3 (W3-D):** Senaryo üretimi şema v1.1.0 dolgusu — 6 fazlı `phases` dizisi (descent açıkça duruyor) + MTOW-üstü `payload.margin_kg` türetimi; 1600 köşeli havuz jsonschema VALID; tier2 determinizmi birebir korundu (`8eb9539`).
- **A9 (W3-B):** Timelapse gerçek panel + **5-nesil tasarım-evrimi animasyonu** — SVG morf (0,6 sn/nesil, CSS transform, hayalet katman), dürüst rozet matrisi (mesh: source/12-düğüm eşiği; graph: ≥5 bağ), tek-nesil davranış aynen (`0bf9833`).

### Milestone — Başarı oranı uçtu: %0 → %33 → %33 → %100 → %67
- **Zincir 4** (seed 43, 5 nesil, 105 sn, 0 hata): gen_000 %33,3 → gen_003 **%100,0 tam başarı** → gen_004 %66,7; skor zinciri 0,3015 → **0,6202** (+%106), şampiyon 3 kez meşru değişti, plateau YOK (evrim sürüyor — karar 17 eşiği aşılıyor). Zincir 3'te varyantlar hep %0'dı; adaptif flare bağlantısı kaldıraç oldu.
- Timelapse final: `artifacts/preview_final/index.html` — 5 nesilde **4 panel de GERÇEK**, tasarım evrimi animasyonlu.
- **Kalıntı (dürüst):** iki partial sonuçta ikiz 204–216 kt hız yasasıyla 5,6 ft eşiğinde takımı sıkıştırıp temassız bırakıyor (failure/nz yok) — kalıcı çözüm ikizin hız yasası (A5 sahası, sonraki dalga).

## [0.9.0] - 2026-12-18 (gündüz dalgası — 5 ajan + koordinatör)

### Added — Faz 3 dalga 2 (W2: 6 teslim + Tier-2 çift-sim)
- **A4 (W2-A):** **Flare/temas nz kırıldı** — üç mekanizmanın birleşik kök nedeni: (1) 1500 ft dalışın `th_lo` kıskacında doyması → burun-aşağı 2,3–3,4° temasta nz 4,2–6,5 g; (2) bu FCS'te **pozitif elevator = burun aşağı** (ölçülmüş) → `−kd·q` anti-sönüm yerine karşı-sönümdü; (3) temas sonrası hdot beslemesi sekme döngüsünü besliyordu (14–15 g tepeler). Düzeltme: latch'li AGl+batış kapılı flare penceresi (batış-servosu → 3,0 ft/s hedef, anti-windup), işaret düzeltmesi + temas sonrası pitch-kilit + yumuşak derotasyon (`d680ef5`).
- **A5 (W2-F):** İkiz flare takip tuning — rate filtre τ 0,20→0,12 (flare faz gecikmesi), kazanç revizyonu, doğrulama vakaları genişledi (`dc1c4e6`).
- **A2 (W2-C):** **Motor itki kapısı** — `export_engine_patch` (F100 turbofan XML, 5 etiket yaması), ölçülmüş spool yasası **r = 68/(BPR+3) %/s** (wiki'deki 90 sabiti ölçümle reddedildi; τ = 35/r), `ENGINE_TARGET_MAP` ile evrim hattına 3 itki hedefi bağlandı; Gen 0 bayt-bayt kimlik + JSBSim gerçek yükleme kanıtlı (`5efe3fc`).
- **A6 (W2-B):** **F-16U köprü reçetesi** — `bridge_recipe.py`: PX4 v1.18.0 kaynağından satır referanslı okuma; **1040 slotunun dolu olduğu tespiti** (çift-kaynak çakışması olacaktı) → resmi özel-model aralığından **22000**; 3 yama noktası + kopya haritası üretici (`a65018c`).
- **A3 (W2-D):** **Tier-2 önceliklendirme** — `tier2_priority.py`: sınırda-skor (0.20 rüzgâr + 0.15 aşırıyük + 0.35 arıza + 0.30 faz) + tür-faz **hücre garantili** seçim; budget=12 → 12/20 hücre, budget=25 → 20/20; determinizm SHA kanıtlı (`575a785`).
- **A10 (W2-E):** **Senaryo şeması v1.1.0** — opsiyonel `payload.margin_kg` (A2 hedefi sözleşmeye bağlandı), `onset_phase` enum'una `descent`, opsiyonel `phases` dizisi; çift-şema geriye-uyum kanıtı (v1.0.0 örnekler yeni şemada VALID) (`0363faf`).
- **Koordinatör — Tier-2 çift-sim zinciri (admin'siz):** PX4 v1.18.0 konteynerde derlendi (**1160/1160**, `bin/px4` 50,6 MB); JSBSim C++ **v1.3.3** kaynak kurulumu (pip sürümüyle eşleşen; 4 gizli engel çözüldü: dev başlıkların yokluğu hedef bloğunu sessizce atlıyordu, boost_filesystem, C++17, Engines kopya boşluğu) (`4cfc893`+`b671f29`).

### Milestone — İlk gerçek JSBSim↔PX4 çift-sim koşumu + zincirde ilk tam başarı
- **F-16U çift-sim boot smoke:** `Simulator connected on TCP port 4560` — JSBSim v1.3.3 FDM + gerçek PX4 otopilot + köprü tek konteynerde; SYS_AUTOSTART=22000 bizim gövde dosyasıyla; 100 sn yaşam kanıtı (`artifacts/a6_bridge_smoke_keylines.txt`).
- **Zincir 3 (seed 43, 123 sn):** gen_000 baseline **%33,3 tam başarı — zincir tarihinde ilk kez** (batış 0,61–0,63 m/s, tema nz ≤1,73 g); şampiyon kuralı tekrar-sarma + değiştirme + plateau duruşu çalışıyor.
- **Ölçülmüş yeni hedef:** varyant flare bandı hassasiyeti — evrimleşmiş gövdeler ≤2,2 m/s yaklaşıyor → flare kapısı (`batış >2,2`) ateşlenmiyor → 1,97–2,10 m/s temasta hard_landing. Kapı AGl-birincil/adaptif yapılacak (sonraki dalga, dar hedef).

### Changed
- Test paketi **206 → 226** (şema v1.1.0: +20). Repo geneli ruff temiz.
- Disk felaketi temizlendi (eski oturum çöpü 86 GB; boşluk 1,1 → 104 GB).

## [0.8.0] - 2026-12-18 (sabah dalgası — 5 ajan + koordinatör)

### Added — Faz 3 derinleşmesi (5 ajan paralel dalgası, koordinatör entegrasyonu)
- **A2:** Yapısal kanat fiziği — `optimize_wing(impose_structural=True)`: kütle geri-beslemesi (kanat kesri 0.13, alan çapası Gen 0) + karar 16 max-G sert cezası → optimum kutu üst köşesinden **iç bölgeye çekildi** (ölçümlü: b=14.0, **S=29.651 m²**, J %43.29↓, `n_limit=2.81` ≤ 3.0, MTOW_est 12053 kg) (`eada198`).
- **A2:** **Aero tablo scaling katmanı** — `xml_export(aero_scaling=True)`: LIFT α-eksenli tablolar + CDDh polar'ı VLM oranlarıyla ölçekler (41 tablo stok f16 açıkğı kapandı); Gen 0 çapası tablolara dokunmaz (bayt-uyum), determinizm sha256 eşit, JSBSim iki model yüklendi (α=5° CL 0.4096→0.4461) (`eada198`).
- **A5:** **Lateral tutuş komple yenileme** — rota→bank PI kaskadı (integral + windup guard), enine-iz PD (`cross_m`), NPFG-ayrımlı integral disiplini, yerde merkez-tutuş, ikiz sadakat ekleri (theta slew, q-kazanç); **kök neden: P-only dış döngü kalıcı crosswind biası** — 6 kök neden raporu + 29 doğrulama vakası (`controller.py` + `verification.py`).
- **A4:** **Go-around = yarı başarı** koşumda (karar 9): sapma>200 m / flare batış>6 m/s / hız<130 kt tetikleri + AGL ve itki koruyucuları; GA kaza ikamesi değil (grid'de doğrulandı) (`0edf64e`).
- **A4:** Arıza derinliği — engine **spool-down** (τ=1.8 sn), flap_gear şiddet-bantlı (donma/rampa/normal), cg_shift üstel rampa, sensor_noise baro+hız kanalları (eski RNG dizileri korunur) (`0edf64e`).
- **A3:** **Stratified arıza profili** — `FailureDistribution` + `gen_failure_stratified`: 20 tür-faz hücresinde dengeli matris, kritik-faz öncelikli ağırlıklar, tür-bantlı şiddet; taban dağılımı yenilendi (karar 33) (`c500dba`).
- **A1:** **Şampiyon seçim kuralı** — `CompositeScore` (tam×1.0 + yarı×0.5 + G-ceza×0.3 + tailstrike×0.2), promote eşiği +0.0001, HOLD'da tekrar-sarma (reddedilen adayın paketi korunur); plateau şampiyon zincirinden (karar 34) (`09ddd95`).
- **Koordinatör:** `px4_sitl/container.py` — Tier-2 **Docker B planı** (admin'siz; `wsl --install` gereksiz): tarama + kurulum planı; daemon v29.7.2 canlı doğrulandı (karar 32) (`d790d89`).
- **Koordinatör:** `_twin_state`'e `cross_m` beslemesi — A5'in enine-iz döngüsü uçuşa bağlandı (karar 37) (`d0fcb26`).
- **Koordinatör:** Zincir yapısal moda bağlandı — `GRADIENT_IMPOSE_STRUCTURAL=True` (karar 35) (`eada198`).

### Milestone — Yatay tutuş çözüldü (entegrasyon zinciri, gerçek)
- `run-gens --n 5 --seed 43` (5 ajanın işi tek ağaçta, 125 sn): sapma **246–3292 m → 0,1–0,2 m** (binlerce katı iyileşme), max_g_p99 3.323→**1.593**, şampiyon kuralı + tekrar-sarma + boost merdiveni ×1→×4 + dürüst plateau duruşu canlı. **Kalan tek engel (ölçülmüş):** TD-anı nz sivrilmesi >3,0 g → `hard_landing` (batış 2,0–2,2 m/s zaten yumuşak; flare derotasyon rötuşu — sonraki dalga).

### Changed
- Test paketi **198 → 206** (container 8, twin doğrulama genişlemesi); `test_twin_state_projects_exactly_state_keys` yeni 10+cross_m sözleşmesine güncellendi.
- Timelapse yenilendi: `artifacts/preview_night2/index.html` (entegrasyon zincirinin gerçek verisi).

## [0.7.0] - 2026-12-18 (gece vardiyası 3)

### Added — Faz 3 açılışı (gradyan evrim + gece koşusu)
- **A2:** Gerçek gradyan-tabanlı `optimize_wing` — hedef `J = CDi(seyir CL) + ε·CD0` (gerçek VLM polar fit), limit kutusu kısıtlı, casadi adım-alt-problemi + Armijo; **J₀ 0.0605 → J* 0.0252 (%58,2)**, 8 iterasyonda yakınsama, deterministik; `apply_optimized` → XML (`wingarea` 300→430,6 ft², `wingspan` 45,9 ft — `visible=True`) → **JSBSim `load_model: True`** (`f945d3e`).
- **A1:** `run-gens` çok-nesilli sürücü — plateau erken-dur, süre bütçesi, hata-toleranslı zincir; gerçek 2-nesil koşum 116 sn (`85c6c1a`).

### Milestone — İlk gerçek plateau duruşu
- `run-gens --n 5` → **5 planlandı, 3 koşuldu, sistem durdu**: son 3 geçerli nesilde net iyileşme 0,00 pp < %0,05 eşiği (plan §2 karar 17 birebir) — 77,6 sn toplam. Zincir: gen_000 max G 3,323 → gen_001 1,552 → gen_002 1,531 (max G %53 düştü; başarı oranı 0'da kaldı — dürüst gözlem: kazanç/profil aksiyonları G'yi iyileştiriyor, başarıyı yatay tutuş sorunu sınırlıyor; Faz 3 devamının hedefi).

### Added — Faz 3 açılışı (gradyan evrim + gece koşusu)
- **A1:** Strateji zincirde — plateau artık ANINDA durdurmuyor: A7 boost merdiveni şansını kullanıyor (×1→×4), zincir hafızası ağırlıkları biriktiriyor; **gerçek 5/5 nesil koştu (146 sn)**, ×4 tavanında da durgunluk sürünce dürüstçe durdu — derin kısıt teşhis edildi (yalın kanat J'si kutu köşesi + görev-katmanı arızaları) (`ca5e3b7`).
- **A1:** Gradyanlı evrim turu — RCA'nın `wing.area` hedefi `optimize_wing`'le yön buluyor (kör ±%2 yerine gerçek gradyan); soğuk ilk tur +26,7 sn, **sıcak nesil başına 0,59 sn**; optimizer çökerse eski yola düş (bayt-uyumluluk kanıtlı) (`ba3e3f4` zinciri: `3eff7ca`→`ca5e3b7` arası).

## [0.6.0] - 2026-12-18 (gece vardiyası 2)

### Added — Faz 2 açılışı (evrim döngüsü gerçek)
- **A1:** `run-gen0 --evolve` — **ilk otomatik evrim turu**: gen_000 RCA'sı → 5 aksiyon → 4 uygulandı (flare kazancı +%9, throttle +%6, flare faz kapısı, kanat +%0.8) → gen_001 gerçek koşum (twin real, 63.9 sn) → paket + defter + fark; max G 2.771 → 1.574 (`8644329`).
- **A2:** `airframe/evolve.py` — aksiyon→gövde uygulaması (16 hedefin tam kapsam kaydı: 5 apply/10 foreign/1 pending; dinamik clamp kanıtlı) + **iniş takımı XML bağlama** (BOGEY z oran-ölçekleme; Gen 0 kimliği bayt-bayt korunur) (`1ec7f29`, `568e514`).
- **A5:** `px4_twin/evolve.py` — kazanç bacağı (5 kazanç eşlemesi + 2 yapısal blok; roundtrip + NaN duman kanıtlı) (`c010605`); aliasing fix (A10 bulgusu) (`28df44f`).
- **A3:** Görev profili bacağı — `apply_profile_actions` (speed_margin, sınırlı; `gen_mission_scenarios(profile=...)`) (`02b5f22`).
- **A4:** Tier-1 ölçekleme profili — gerçek uçuş/sn eğrisi; düzeltme: gerçek uçuş 8,96 sn → 1M/5 işçi ≈ 635 saat (plan §10 revizyonu, karar 30: Tier-1 15–30k/nesil) (`6ca51c9`); **batış metriği kök-neden düzeltmesi** (td_sink vs sink_max etiket birleşmesi; şema tanımına uygun temas penceresi ortalaması) (`5f40341`).
- **A8:** Nesil defteri — `build_ledger`/`plateau_check` (3 nesil <%0.05 kuralı) + `ledger_table` CLI (`42ff63a`).
- **A9:** Oynatıcı gerçek veriye bağlandı — `--from-run` (gerçek yörünge + metrik paneller; yer tutucularda dürüst rozet) (`103015c`).
- **A10:** +75 test → **198 test** (evrim zinciri, defter, batış, ikiz polarite) (`9a4a4be`, `893e5ee`).

- **A2:** **AeroSandbox 4.2.10 py3.14'te kuruldu** (wheel'ler mevcut, çakışma yok) → `designer.analyze_wing` gerçek VLM: CL_α 3,309/rad, CD0 0,00518, k≈1/(πeAR) ✓; duyarlılık kontrolü ±%2 alan; maliyet: ısınma sonrası VLM ~0,02 sn (Faz 3 maliyet verisi) (`ba3e3f4`).
- **A4:** Seyir sıkıştırma `cruise_speedup` — 4× → **%29 duvar kazancı** (outcomes korunur; 8× G>3 nedeniyle reddedildi; speedup=1 bayt-determinizmli) (`d80a9f0`). **Karar 31:** gece Tier-1 koşularında 4×.
- **A1:** Profil bacağı zincire bağlandı — 5/5 aksiyon uygulanıyor; `profile.json` izi + nesiller-arası profil birikimi (`3eff7ca`).
- **A1:** `run-gens N` — çok-nesilli sürücü: plateau erken-dur, süre bütçesi, hata-toleranslı zincir; gerçek 2-nesil koşum 116 sn (`85c6c1a`).

### Fixed
- A10'un bulduğu aliasing: `PX4Twin.step` döndüğü sözlüğü dahili durumla paylaşıyordu (`28df44f`).
- A4'ün profil koşumunda görünen batış tutarsızlığı: iki ölçüm tek etikette birleşmişti — sözleşme alanı artık temas penceresi ortalaması (`5f40341`).

## [0.5.0] - 2026-12-17/18 (gece vardiyası)

### Added — Faz 1 kapanışı (kapalı döngü GERÇEK)
- **A5:** Gerçek `PX4Twin.step()` — ampirik polarite probuyla (JSBSim f16 üzerinde ölçülmüş: elevator += burun aşağı, rudder havada ters) PID hukuku; sentetik bitki doğrulaması **22/22 PASS** (`px4_twin/verification.py`); dönüş sözleşmesi: 6 drivable kanal sözlüğü (`af7ec33`).
- **A4:** İkiz komut bağlama — `--twin real|fallback`; fallback Gen-0 v1 ile **bayt-bayt özdeş**, real modda 3/3 uçuş uçtan uca tamam; ilk ölçülmüş evrim hedefi: **yatay tutuş** (merkez hattı 246–3.292 m açılıyor, G ~2,5→1,5) (`804604c`).
- **A1:** `run-gen0` uçtan uca mini-nesil — plan→senaryo→gerçek koşum→metrik→snapshot(sha256 doğrulandı)→olay günlüğü; Gen 0 tabanı: **%33,3 tam başarı** (`04934c6`).
- **A10:** İş-mantığı test paketi: **21 → 123 test** (`22c4d81`).

### Added — Faz 1 (dalga 5, ajanlar paralel)
- **A2:** F-16U dönüşüm katmanı (`ConversionSpec`/`convert`/`compare`: pilot −136 kg, aviyonik +45 kg, payload 0–200 kg, %MAC ilk-geçiş tahmini) + **parametrik f16 XML üreticisi** (`export_f16_variant`: gerçek JSBSim `f16.xml`'i patch'leyip self-contained varyant dizini yazar; JSBSim `load_model` + `load_ic` ile doğrulandı; `mass_balance_xml` çift-sayım hatası düzeltildi) (`8435263`, `bbf2e7e`).
- **A4:** jsbsim 1.3.3 `.venv`'e kuruldu; **smoke test** (f16 + reset00, gerçek koşum) → Tier-1 maliyet sabiti: 0,019–0,020 ms/adım, tam görev ≈ 1,16 sn, 1M/5 işçi ≈ 65 saat üst sınır (dengeleyici kollar plan §10'a işlendi) (`086807a`).
- **A5:** f16 FCS ↔ PX4 kanal haritası: ham XML'den doğrulanmış **10 gerçek kanal**, `drivable`/gömülü-yasa bayrakları, bypass raporu (Risk 1) (`65c0a32`).
- **A6:** Tier-2 readiness taraması: bu makine **WSL_ONLY** (yalnız docker-desktop dağıtımı); `BridgeConfig` + `launch_command` (`make px4_sitl jsbsim_f16u_jet`) + sıralı `setup_plan` merdiveni; kurulum sabah onayına bırakıldı (`0ebc7f5`).
- **A1:** Gen 0 plan üretici (`plan-gen0`, %5 huni kuralı, append-only olay günlüğü) (`22a4fa0`).
- **A3:** Tam görev profili motoru: 6 fazlı F-16 ölçekli profil (760 sn), rüzgâr zarf ölçekleme, sözleşme-uyumlu senaryo üretimi (`22a4fa0`).
- **A7:** Kök neden → evrim aksiyonu haritası (16 aksiyon, birleştirme + ağırlık sıralaması) (`96bfbdb`).
- **A8:** Snapshot okuyucu: `verify_hashes` (yeniden sha256), `diff_generation` (nesil delta raporu), CLI (`verify`/`diff`) (`63ff14b`).
- **A10:** İş-mantığı test paketi: **21 → 123 test** (6 yeni dosya, <4 sn) (`22c4d81`).

### Changed
- Remote URL'e kullanıcı adı gömüldü — GCM iki-hesap belirsizliği giderildi, etkileşimsiz push çalışıyor.
- Dependabot PR'leri birleştirildi: actions/checkout v7, actions/setup-python v7 (`c93d900`).
- README hero görseli tam genişlik; görseller `assets/`'e alındı, galeri bölümü (`78bf0c0`, `b2e164e`).

### Decisions
- **Faz 0 kapatıldı:** jet modeli taraması → **F-16** (tek `PRODUCTION` modeli; rapor `docs/jet_model_scan.md`) (`351f928`).
- **Karar 29:** F-16 → F-16U insansızlaştırma hattı; Gen 0 = insanlı referans (`a3cebec`).

## [0.4.1] - 2026-12-17

### Added
- **Dalga 0:** A1 orkestratör (`config`/`state`/CLI); A3 senaryo motoru (1.500 grid köşesi + seeded Monte Carlo, deterministik); A10 sözleşme altyapısı (7 JSON Schema + geçerli örnekler + `OWNERSHIP.toml`) ve 21 test.
- **Dalga 1:** A2 gövde (`AircraftDefinition`, sabit `LimitBox`, XML export iskeleti, lazy AeroSandbox); A4 JSBSim koşumcu (`Tier1Runner`, 5 işçi, batching gerçek); A5 PX4 ikizi (`PX4Twin` sözleşme gidiş-dönüşü + gerçek PID/slew/saturation yardımcıları); A6 PX4 SITL (`Tier2Runner`, **gerçek** `detect_wsl()`/`check_px4_install()`).
- **Dalga 2:** A7 metrik/RCA motoru (**gerçek** `evaluate`, kural tabanlı `classify_root_cause`, `detect_plateau`); A8 snapshot yazarı (`gen_NNN` paketi, sha256'lı manifest, parquet→jsonl fallback); A9 timelapse oynatıcı (tek sayfalık HTML, 4 panel: tel kafes canvas / Mermaid / yörünge SVG / performans eğrileri + generation slider).
- Tanıtım videosu (`assets/evolution_concept.mp4`) ve README gömümü.
- Üçüncü taraf bildirim dosyası (`THIRD_PARTY_NOTICES.md`) + README teşekkür tablosu.

### Changed
- `pyproject.toml`: lisans alanı SPDX biçimine geçildi (setuptools ≥77 uyumu).
- Kod tabanındaki tür hataları ruff TRY004 gereği `ValueError` → `TypeError` olarak ayrıştırıldı.

### Fixed
- `cg_fraction` sözleşme örneği 0.42 → 0.31 (sabit limit kutusuyla uyum — A2 çapraz bulgusu).
- A8: `champion_flight` boş payload durumunda sıfır satırlık jsonl yazımı (sözleşmedeki `minLength: 1` korunur).

## [0.4.0] - 2026-12-17

### Added
- 30 kararlık tasarım anketi sonuçları; plan v0.4 olarak `plan.md`'de (Karar Kaydı §2).
- 10-Agent paralel yürütme mimarisi: A1–A10 rolleri, klasör sahipliği, 7 donmuş sözleşme, dalgalar (plan §14).
- Profesyonel repo iskeleti: README, CI (lint + test), pyproject, .editorconfig, pre-commit.
- `contracts/`: 7 JSON Schema sözleşmesi + geçerli örnekler + `OWNERSHIP.toml` sahiplik tablosu.
- A1–A9 modül iskeletleri (typed stub'lar) + A10 testleri (`test_contracts`, `test_ownership`).
- Katkı altyapısı: CONTRIBUTING, PR/issue şablonları, geliştirme kurulum betikleri.
