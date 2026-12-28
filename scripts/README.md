# `scripts/` — Demo ve toplu koşu betikleri

Bu klasördeki betikler `engine.worker` + `admin.server` + SQLite kuyruğunu uçtan uca
çalıştıran **gerçek uçuşlu** entegrasyon demolarıdır. Ortak HTTP istemcisi, bekleme
döngüleri, motor komut satırı kurucusu, biçimleme ve özet adı yardımcıları
[`_demo_common.py`](_demo_common.py) içinde toplanmıştır; betikler yalnız stdlib ve depo
içi modülleri kullanır, **jsbsim import etmez** (jsbsim yalnız motor sürecinde yüklenir).

Kurulum: depo kökünde PowerShell'de

```powershell
.\.venv\Scripts\python -m pip install -e ".[dev,sim]"   # tam kurulum (jsbsim dahil)
```

Tüm betikler `python scripts/<betik>.py --help` ile parametrelerini listeler; çıkış
kodları: **0** başarılı, **1** doğrulama başarısız (özet `ok: false`), **2** kullanım/başlatma
hatası (`Hata: ...`).

## Betikler

| Betik | Ne yapar | Varsayılan çıktılar |
|-------|----------|---------------------|
| [`w6_demo.py`](w6_demo.py) | W6 uçtan uca duman demosu: paneli gerçek HTTP ile başlatır, `--flights` senaryoluk parti üretir, `--engines` adet ayrı `engine.worker` sürecini aynı kuyruktan koşturur, `/api/state` + `/evaluation` + `/api/jobs/<id>/telemetry` okur. `ok` için tüm işler `done`, `failed == 0`, `evaluated == flights`, **tüm motor çıkış kodları 0 ve zaman aşımı yok** gerekir. | `artifacts/w6_demo_run/queue.sqlite3`, `artifacts/w6_demo_run/runs/`, `artifacts/w6_demo_run/demo_summary.json`, `runs/demo_engine_<i>.log` |
| [`w63_demo.py`](w63_demo.py) | W6.3 demosu: `admin.auth.add_user` ile kullanıcı dosyası (admin + viewer), 401/403/200 rol doğrulaması, çerezli oturum, gerçek uçuşlu partide **parça-içi kooperatif iptal** (`--cancel-index`), otomatik telemetri saklama (`--telemetry-retention-days`; sahte eski dosya eşiğin her zaman üstündedir), isteğe bağlı büyük sentetik parti (`--big-batch`, SQL agregasyonlu `/evaluation` + `/breakdown` süreleri), denetim kaydı kontrolü. | `artifacts/w63_demo_run1/queue.sqlite3`, `artifacts/w63_demo_run1/runs/`, `users.json`, `demo_summary.json`, `demo_worker.log` |
| [`w7_batch.py`](w7_batch.py) | W7 uçuş kalitesi toplu koşusu: sabit **90 senaryoluk** `W7_AXES` setini (3 hız × 3 yön × 2 kütle × 5 arıza türü) kuyruk + panel + tek `engine.worker` süreciyle (gerçek JSBSim + PX4 ikizi) boşaltır; değerlendirme/`/breakdown` özetini, `--compare-with-batch` verilmişse `/api/compare` yanıtını yazar. | `artifacts/w7_quality/queue.sqlite3`, `artifacts/w7_quality/runs/`, `w7_<slug>[_<YYYYmmdd-HHMMSS>].json`, `..._compare.json`, `..._worker.log` |
| [`baseline_gate.py`](baseline_gate.py) | W12 D1 **KAPI 1 taban kapısı** (jsbsim'i yalnız koşum anında kullanır; diğer betiklerin aksine kuyruk/panel açmaz): `--mode gate` (varsayılan; tohum 44+145 × `--count` gerçek uçuş, `default_aircraft_definition()` = `example()` 2×76000 N — W12.6 iki motorlu taban, tek motor fallback kaldırıldı; taban parmak izi `cb3cd636aed54b5f…` — + `DEFAULT_AUTOPILOT_DEF`, `use_twin_commands=True`, paralel `ProcessPoolExecutor` + `worker_entry`; eşik `--min-full 38`), `continuity` (450↔449 kt aynı senaryolarda; fark ≤ `--max-diff 1`), `symmetry` (gaz 0.5, 2 s; iki motor itki farkı < %1), `static-thrust` (statik tam gaz; toplam itki tanımın ±%3'ü), `all` (hepsi tek JSON; herhangi biri başarısızsa çıkış 1). **W12 D2:** `--autopilot synthesized` (KAPI 2 sentez ölçümü: `synthesize_autopilot(aircraft_def, DEFAULT_AUTOPILOT_DEF, seed=--synth-seed)` çıktısı) ve `--synth-seed`; gate JSON'unda `per_seed[].td_speed_error_abs_median_kt` + üst düzey `td_speed_error_abs_median_kt` (temas hızı medyan |hata|), `autopilot`, `synth_seed`, `synthesis`. `example` ve `example_two_engine` artık birebir aynı 2×76000 N tanımıdır (W12.6). | `artifacts/w12_gate1/<mode>.json` (`all` → `gate1.json`); `--json <yol>` ile değiştirilir |
| [`w12_6_ap_validation.py`](w12_6_ap_validation.py) | W12.6 otopilot yakıt/güvenlik doğrulama aracı (**KAPI 4 kabul aracı DEĞİL**, geliştirme doğrulaması): 5 tohum (varsayılan 1040–1044) sentez (`--reuse-dir` ile önbellekten) + ara kapı 44+145 × 20 ≥ 38 tam + sabit-rota yakıt farkı hedefi ≤ `--fuel-max-rel` (−%2) ve AP full_rate ≥ DEFAULT; çıktı `schema="w12_6_ap_validation/1"`, `is_kapi4_acceptance=false`, Türkçe `reasons`. KAPI 4 kararı yalnız `scripts/w12_acceptance.py` + son denetim (9000–9099) ile verilir. | `artifacts/w12_6_ap_validation/ap_validation.json` |

### `baseline_gate.py` (W12 D1; D2: `--autopilot synthesized`)

| Parametre | Varsayılan | Açıklama |
|-----------|-----------|----------|
| `--mode` | `gate` | `gate\|continuity\|symmetry\|static-thrust\|all`. |
| `--seeds` | `44,145` | Virgülle ayrılmış tohumlar (kapı havuzu: 44 ve 145). |
| `--count` | `20` | Tohum başına senaryo (40 uçuşluk kapı; PR CI'da `4` → 8 uçuş). |
| `--min-full` | `38` | `gate` için en az `full_success` sayısı (PR CI'da `7`). |
| `--workers` | `min(max(1, cpu-4), uçuş)` | Paralel uçuş işçi süreç sayısı. |
| `--aircraft` | `example` | `example` ya da aile adı (`conventional`, `tandem`, ...). |
| `--max-diff` | `1` | `continuity` için izinli en çok farklı uçuş. |
| `--autopilot` | `default` | `default` (`DEFAULT_AUTOPILOT_DEF`) ya da `synthesized` (W12 D2 KAPI 2: `px4_twin.synthesis.synthesize_autopilot(aircraft_def, DEFAULT_AUTOPILOT_DEF, seed=--synth-seed)`; yalnız `gate`, `continuity`, `all` kiplerinde). |
| `--synth-seed` | `0` | `--autopilot synthesized` için sentez tohumu (negatif olamaz; ayar havuzu tohumu `1000 + (seed mod 1000)`). |
| `--json` | `artifacts/w12_gate1/<mode>.json` | JSON çıktı yolu. |

JSON (gate) ek alanları: `autopilot` (`"default"` | `"synthesized"`), `synth_seed` (int | null),
`synthesis` (sentezliyse: `ok/method/reasons/margins/trim_points/objective/elapsed_s/stage1/stage2`),
`per_seed[].td_speed_error_abs_median_kt` / `td_speed_error_kt_n` ve üst düzey
`td_speed_error_abs_median_kt` (tüm uçuşların medyan |`td_speed_error_kt`| değeri); her uçuş kaydı
`td_speed_error_kt` taşır. Sentez çıktısı `autopilot_def` üretemezse betik `Hata:` basıp çıkış 2 verir.

```powershell
.\.venv\Scripts\python scripts/baseline_gate.py --mode all --json artifacts/w12_gate1/gate1.json
.\.venv\Scripts\python scripts/baseline_gate.py --mode gate --seeds 44,145 --count 4 --min-full 7 --json artifacts/w12_gate1/gate_pr.json
# W12 D2 KAPI 2 — sentezli otopilotla 40 uçuşluk sağlam taban (sentez ~102 s + kapı ~20 s)
.\.venv\Scripts\python scripts/baseline_gate.py --mode gate --autopilot synthesized --synth-seed 0 --seeds 44,145 --count 20 --min-full 38 --workers 20 --json artifacts/w12_gate2/default_synth_gate.json
```

### `w6_demo.py` parametreleri

| Parametre | Varsayılan | Açıklama |
|-----------|-----------|----------|
| `--flights N` | `4` | Senaryo (uçuş) sayısı; çift olmalı (≥ 2; arıza türleri `none`/`engine` dönüşümlü). |
| `--engines N` | `2` | Paralel ayrı motor süreci sayısı. |
| `--chunk N` | `2` | Motor başına tek claim'de iş sayısı. |
| `--workers-per-engine N` | `1` | Motor süreci başına Tier-1 işçi sayısı. |
| `--telemetry-mode` | `failed` | `failed\|all\|first\|none` telemetri politikası. |
| `--pool-mode` | `auto` | `auto\|per_chunk\|persistent` işçi havuzu kipi. |
| `--queue YOL` | `artifacts/w6_demo_run/queue.sqlite3` | Kuyruk SQLite dosyası. |
| `--runs-dir YOL` | `artifacts/w6_demo_run/runs` | Koşum çıktı kökü. |
| `--port N` | `0` | Panel portu (0 = boş port). |
| `--timeout S` | `600` | Motorlar için toplam süre sınırı (sn). |
| `--quiet` | kapalı | Yalnız özeti bas. |

```powershell
.\.venv\Scripts\python scripts/w6_demo.py --flights 4 --engines 2 --telemetry-mode all
.\.venv\Scripts\python scripts/w6_demo.py --flights 4 --engines 1 --workers-per-engine 2 --chunk 2 --pool-mode persistent --telemetry-mode all
```

### `w63_demo.py` parametreleri

| Parametre | Varsayılan | Açıklama |
|-----------|-----------|----------|
| `--flights N` | `4` | Gerçek uçuş senaryosu sayısı; çift olmalı (≥ 2). |
| `--chunk N` | `0` (= `flights`) | Motor parça boyu; `2..flights` arası (tek parçada iptal için). |
| `--cancel-index N` | `-1` (son iş) | Parçada iptal edilecek işin 0-tabanlı sırası (`1..chunk-1`). |
| `--cancel-poll S` | `0.5` | İşçi iptal gözcüsü yoklama aralığı (sn). |
| `--telemetry-retention-days N` | `1.0` | Otomatik telemetri saklama yaş eşiği (gün). Sahte eski dosyanın yaşı `max(3.0, N + 1.0)` gündür; **N > 3 de doğru çalışır** (H54). |
| `--big-batch N` | `30000` | Büyük sentetik parti iş sayısı (`0` kapalı; 3000'in katı, 3000..48000). |
| `--queue YOL` | `artifacts/w63_demo_run1/queue.sqlite3` | Kuyruk dosyası (varsa betik durur: temiz dizin verin). |
| `--runs-dir YOL` | `artifacts/w63_demo_run1/runs` | Koşum çıktı kökü; `users.json`/özet/log da bunun üst dizinine yazılır. |
| `--timeout S` | `300` | Motor için süre sınırı (sn). |
| `--quiet` | kapalı | Yalnız özeti bas. |

```powershell
.\.venv\Scripts\python scripts/w63_demo.py --flights 4 --big-batch 30000
.\.venv\Scripts\python scripts/w63_demo.py --queue artifacts/w63_demo_run2/queue.sqlite3 --runs-dir artifacts/w63_demo_run2/runs --telemetry-retention-days 14
```

Not: `users.json`, özet ve worker log'u `<runs-dir>/../` (demo dizini) altına yazılır;
kuyruk dosyası varsa betik `Hata: kuyruk dosyası zaten var ...` ile çıkış 2 verir.

### `w7_batch.py` parametreleri

| Parametre | Varsayılan | Açıklama |
|-----------|-----------|----------|
| `--queue YOL` | `artifacts/w7_quality/queue.sqlite3` | Kuyruk SQLite dosyası. |
| `--runs-dir YOL` | `artifacts/w7_quality/runs` | Koşum çıktı kökü; özet/karşılaştırma/log bunun üst dizinine yazılır. |
| `--label ETİKET` | `W7` | Parti etiketi ve özet adı kökü (`w7_<slug>.json`). |
| `--workers N` | `5` | Motor işçi süreç sayısı. |
| `--chunk N` | `10` | Parça boyu. |
| `--telemetry-mode` | `failed` | `failed\|all\|first\|none` telemetri politikası. |
| `--pool-mode` | `persistent` | `auto\|per_chunk\|persistent` işçi havuzu kipi. |
| `--reuse` | kapalı | Aynı fiziksel senaryo + tanım paketi bitmiş işi yeniden kullan; **A/B için kapalı kalmalı** (her koşu taze gerçek uçuş). |
| `--compare-with-batch ID` | — | Aynı kuyrukta önceki parti kimliği: `/api/compare?a=<eski>&b=<yeni>` çağrılır ve `..._compare.json` yazılır. |
| `--timeout S` | `1800` | Motor için süre sınırı (sn). |

CLI sözleşmesi (koordinatör A/B aracı olarak bu adlarla çağırır): `--queue --runs-dir
--label --workers --chunk --telemetry-mode --pool-mode --reuse --compare-with-batch
--timeout`; `W7_AXES` 90 senaryoluk sabit settir.

```powershell
# W7 öncesi taban koşusu (taze uçuşlar)
.\.venv\Scripts\python scripts/w7_batch.py --queue artifacts/w7_quality/queue.sqlite3 --runs-dir artifacts/w7_quality/runs --label "W7 oncesi"
# W7 sonrası koşu + önceki partiyle karşılaştırma
.\.venv\Scripts\python scripts/w7_batch.py --queue artifacts/w7_quality/queue.sqlite3 --runs-dir artifacts/w7_quality/runs --label "W7 sonrasi" --compare-with-batch <onceki_batch_id>
```

**W7 notu (G18):**
- Aynı `--label` ile ikinci koşuda özet dosyası **ezilmez**: `w7_<slug>.json` varsa ad
  zaman damgasıyla `w7_<slug>_<YYYYmmdd-HHMMSS>.json` olur (aynı saniyede çakışırsa
  `-2`, `-3` …); karşılaştırma ve log dosyaları da aynı kökü kullanır.
- Kuyruk/panel açılamazsa (ör. şema uyumsuzluğu) ham traceback yerine
  `Hata: panel açılamadı: ...` basılır ve çıkış kodu **2** olur.
- `ok` koşulu: zaman aşımı yok, motor çıkış kodu 0, `counts.total == üretilen`,
  `pending == running == failed == canceled == 0` ve `evaluated == üretilen`.
- Standart dışı `--label` karakterleri dosya adında `_` olur (Türkçe harfler korunur).

## `_demo_common.py` — ortak yardımcılar

| Yardımcı | Görev |
|----------|-------|
| `REPO_ROOT`, `SCRIPT_DIR` | Depo kökü / `scripts/` yolu; ikisi de `sys.path`'e eklenir. |
| `PanelClient(base)` | Kendi çerez kavanozuyla (`HTTPCookieProcessor`) panel API'sine istek atar; `call(...) -> (durum, JSON, küçük harfli başlıklar)`. |
| `http_json(base, method, path, body=None, *, timeout=120, headers=None)` | Çerezsiz JSON isteği → `(durum, JSON ya da None)`; HTTP hata yanıtlarını istisna yükseltmeden döndürür. |
| `wait_settled(hedef, batch_id, *, timeout_s=20, rows_limit=None, poll_s=0.1, request_timeout=120)` | Partide bekleyen/koşan iş kalmayana dek `/api/batches/<id>/evaluation` yoklar. |
| `wait_all_running(client, batch_id, count, proc, *, timeout_s=90, poll_s=0.05)` | Partideki tüm işler `running` olana dek (ya da motor çıkana dek) bekler. |
| `worker_command(queue_path, runs_root, chunk, worker_id, workers=1, poll=0.25, once=True, telemetry_mode="all", pool_mode="auto", extra_args=())` | `python -m engine.worker ...` komut satırı; `extra_args` `--pool-mode` sonrasına eklenir. |
| `fmt_num(value, digits=3, *, text=True)`, `fmt_rate(value)` | Türkçe özetlerde sabit ondalık biçimleme (`bool`/`None` → `-`). |
| `slugify(label, fallback="kosu")` | Etiketten güvenli dosya adı kökü. |
| `unique_summary_path(out_dir, stem, *, suffix=".json", now=None)` | Çakışmada zaman damgalı özet yolu (`<stem>_<YYYYmmdd-HHMMSS><suffix>`). |

Birim testleri: `tests/test_scripts_common.py` (ağsız; sahte `urlopen`/opener,
`w63_demo.retention_age_days` ve üç betiğin `--help` dumanı).
