# Operatör Rehberi — evo_plane (v0.16.0, W7)

Bu rehber W6/W6.3 temelli **tek kuyruk + motor işçisi + yönetim paneli** altyapısının W7
ile gelen operatör araçlarını uçtan uca anlatır: kurulumdan `doctor`'a, kullanıcı
yönetiminden panele, senaryo üretiminden motor işçisine, izleme/değerlendirmeden bakıma ve
sorun gidermeye kadar.

Tüm komutlar **depo kökünden** PowerShell'de çalıştırılır (satırlar ayrı ayrı ya da `;` ile
zincirlenir; `^` satır devamı yoktur). Örneklerde `.\.venv\Scripts\python` kullanılır;
`python` PATH'te doğru ortamı gösteriyorsa o da olur.

| Kısa yol | Anlam |
|----------|-------|
| `PY` | `.\.venv\Scripts\python` |
| Kuyruk | `artifacts/w6_queue/queue.sqlite3` (`EVO_QUEUE` ile ezilir) |
| Koşum kökü | `artifacts/w6_runs` (`EVO_RUNS_DIR` ile ezilir) |
| Kullanıcı dosyası | `artifacts/w6_admin/users.json` (`EVO_USERS_FILE` ile ezilir) |

Operasyon CLI'larının tümü `--version` destekler (`python -m engine.tools --version`,
`python -m admin.auth --version`, `python -m admin.server --version`,
`python -m engine.worker --version`, `python -m orchestrator.cli --version`,
`python -m scenarios.batch --version`, `python -m admin.tls --version`,
`python -m runner_jsbsim.runner --version`).

---

## 1. Kurulum ve ilk kontrol

```powershell
# Tam kurulum (geliştirme + simülasyon: jsbsim, aerosandbox, casadi, pymavlink)
.\.venv\Scripts\python -m pip install -e ".[dev,sim]"

# Kurulum/ortam denetimi (G01): python/jsbsim sürümü, importlar, kuyruk integrity_check,
# şema sürümü, varsayılan tanım paketi, dizin izni/disk, port, 9 sözleşme şeması
.\.venv\Scripts\python -m engine.tools doctor
.\.venv\Scripts\python -m engine.tools doctor --json
```

- `doctor` çıkış kodları: **0** tümü iyi (uyarılar olabilir), **1** kritik sorun (ör. bozuk
  kuyruk/şema), **2** kullanım hatası. Ayrıntı için `--json` çıktısı betiklerde
  kullanılabilir. Denetlenenler: Python sürümü, `jsbsim`, gerekli modül importları, kuyruk
  dosyası (`PRAGMA integrity_check`, şema sürümü, parti/iş sayısı, `default_def`),
  `runs_root` yazılabilirliği + boş disk, `127.0.0.1:8765` portu, 9 sözleşme şeması + örnek
  dosyalar. Ek bayraklar: `--queue Q`, `--runs-root R`.
- Simülasyon bağımlılıkları yoksa yalnız panel/kuyruk/`engine.tools`/`scenarios.batch`
  çalışır; **gerçek uçuş** için `.[sim]` gerekir (`jsbsim` yalnız `engine.worker`/runner
  sürecinde yüklenir).
- Kuyruk ve koşum yollarını oturum bazında ayırmak için ortam değişkenleri:

```powershell
$env:EVO_QUEUE = "artifacts/w7_queue/queue.sqlite3"
$env:EVO_RUNS_DIR = "artifacts/w7_runs"
$env:EVO_USERS_FILE = "artifacts/w7_admin/users.json"
```

---

## 2. Kullanıcı yönetimi (`admin.auth`)

Kullanıcı dosyası PBKDF2-HMAC-SHA256 ile tuzlanmış parolaları ve oturum çerezlerini imzalayan
`session_secret`'ı taşır. `--file` verilmezse `EVO_USERS_FILE`, o da yoksa
`artifacts/w6_admin/users.json` kullanılır. Parola **en az 8 karakter** olmalıdır; parolayı
komut geçmişine yazmamak için `--password-stdin` (ya da etkileşimli `getpass`) kullanın.

```powershell
$U = "artifacts/w6_admin/users.json"

# İlk yönetici (dosya yoksa oluşturulur; parola sorulur)
.\.venv\Scripts\python -m admin.auth add-user --file $U --user admin --role admin

# Parolayı borudan verme (PowerShell)
"Guclu-Bir-Parola-42" | .\.venv\Scripts\python -m admin.auth add-user --file $U --user ayse --role operator --password-stdin

# Parola değiştirme (oturumları kapatmak için ayrıca rotate-secret gerekir)
"Yeni-Parola-2026" | .\.venv\Scripts\python -m admin.auth set-password --file $U --user admin --password-stdin

# Tüm oturum çerezlerini anında geçersiz kıl (session_secret yenilenir)
.\.venv\Scripts\python -m admin.auth rotate-secret --file $U

# Kullanıcıları listele; son giriş zamanı denetim kaydından okunur
.\.venv\Scripts\python -m admin.auth list-users --file $U --with-last-login --queue artifacts/w6_queue/queue.sqlite3

# Rol değiştirme / silme
.\.venv\Scripts\python -m admin.auth set-role --file $U --user ayse --role viewer
.\.venv\Scripts\python -m admin.auth remove-user --file $U --user ayse
```

| Rol | Yetki |
|-----|-------|
| `viewer` | Yalnız GET: panel, değerlendirme/kırılım/karşılaştırma, iş/telemetri/CSV indirme, `/api/me` |
| `operator` | `viewer` + parti üret/CSV içe aktar/tahmin, CSV dışa aktar, parti `retry-failed`/`cancel`, iş `retry`/`cancel`, parti notu; **parti/iş silme ve kullanıcı yönetimi yok** |
| `admin` | Hepsi: parti/iş silme, `GET/POST /api/users`, telemetri budama, tüm operatör işlemleri |

- Oturum çerezi `HttpOnly; SameSite=Strict` (TLS'te ayrıca `Secure`) ve `--session-hours`
  (varsayılan 12 saat) boyunca geçerlidir; kalan süre `GET /api/me` → `expires_at` alanındadır.
- **W7/H01:** her istekte kullanıcı ve rolü dosyadan tazelenir; kullanıcı silinir ya da rolü
  düşürülürse eski çerez bir sonraki istekte geçersiz olur. `rotate-secret` tüm oturumları
  anında kapatır. Parola değişimi tek başına eski çerezleri sonlandırmaz; gerekiyorsa
  `rotate-secret` çalıştırın.
- Denetim: giriş/çıkış (`auth.login`/`auth.logout`), kullanıcı işlemleri (`user.*`) ve panel
  mutasyonları `audit` tablosuna yazılır; `list-users --with-last-login` son `auth.login`
  zamanını gösterir.

---

## 3. Panel başlatma (`admin.server`)

Üç kimlik doğrulama modu vardır:

| Mod | Nasıl | Kimlik |
|-----|-------|--------|
| `open` | `--users-file` ve `--token` yok | Yerel geliştirme; aktör `X-Admin-Actor` ya da `admin` |
| `token` | Yalnız `--token SIR` | Her istekte `X-Admin-Token: SIR` başlığı (eski `?token=` de kabul edilir); aktör `X-Admin-Actor` ya da `admin` |
| `users` | `--users-file <dosya>` (yanına `--token` eklenebilir) | `POST /api/login` → imzalı oturum çerezi; token da verildiyse token admin sayılır |

```powershell
# Açık mod (yalnız yerel geliştirme)
.\.venv\Scripts\python -m admin.server --port 8765

# Token modu
.\.venv\Scripts\python -m admin.server --port 8765 --token "uzun-rastgele-sir"

# Users modu (+ isteğe bağlı token) — tarayıcı: http://127.0.0.1:8765/
.\.venv\Scripts\python -m admin.server --queue artifacts/w6_queue/queue.sqlite3 --users-file artifacts/w6_admin/users.json --session-hours 12 --port 8765

# TLS 1.2+ (users moduyla birlikte önerilir) — tarayıcı: https://127.0.0.1:8765/
.\.venv\Scripts\python -m admin.server --users-file artifacts/w6_admin/users.json --port 8765 --ssl-cert cert.pem --ssl-key key.pem
```

| Bayrak | Varsayılan | Açıklama |
|--------|-----------|----------|
| `--queue PATH` | `EVO_QUEUE` ya da `artifacts/w6_queue/queue.sqlite3` | Kuyruk SQLite dosyası (yoksa oluşturulur) |
| `--host` / `--port` | `127.0.0.1` / `8765` | Dinleme adresi/portu (`--port 0` boş port seçer) |
| `--users-file PATH` | — | Kullanıcı JSON dosyası (varsa users modu); dosya yok/bozuksa panel açılmaz |
| `--token SIR` | — | Paylaşılan sır; users moduyla birlikte verilirse token admin sayılır |
| `--session-hours S` | `12` | Oturum çerezi geçerliliği (saat) |
| `--ssl-cert FILE` / `--ssl-key FILE` | — | PEM sertifika + özel anahtar (birlikte verilmeli; TLS 1.2+) |
| `--runs-root DIR` | `EVO_RUNS_DIR` ya da `artifacts/w6_runs` | Koşum çıktı kökü (telemetri yedeği) |
| `--defs-root DIR` | `artifacts` | Tanım paketi keşfi (`*_run/autopilot_def.json`) |
| `--stale-s S` | — | İşçi kalp atışı bayat eşiği (sn) |
| `--open` / `--verbose` | kapalı | Tarayıcıyı aç / HTTP istek günlüğü |

**TLS sertifikası:**

```powershell
# openssl varsa kendinden imzalı sertifika + anahtar (cert.pem, key.pem)
.\.venv\Scripts\python -m admin.tls gen --out-dir artifacts/w6_admin --days 365 --cn localhost
# PEM dosyalarını ve eşleşmeyi doğrula (bitiş uyarısı dahil)
.\.venv\Scripts\python -m admin.tls check --cert artifacts/w6_admin/cert.pem --key artifacts/w6_admin/key.pem
.\.venv\Scripts\python -m admin.server --users-file artifacts/w6_admin/users.json --port 8765 --ssl-cert artifacts/w6_admin/cert.pem --ssl-key artifacts/w6_admin/key.pem
```

`admin.tls gen` `cert.pem` + `key.pem` üretir (SAN: CN, `localhost`, `127.0.0.1`; `--days`
1..3650, varsayılan 365) ve `openssl`'in PATH'te olmasını ister; yoksa açık Türkçe hata +
çıkış 2 verir. `admin.tls check` PEM başlıklarını, sertifika/anahtar uyumunu ve bitiş
tarihini denetler; 30 günden az kaldıysa uyarı basar. TLS açıkken URL `https://` olur ve
oturum çerezine `Secure` eklenir. Sertifika/anahtar eşleşmiyorsa ya da dosya yoksa panel
`Hata: ...` ile açılmaz; `admin.tls check` nedenini söyler.

---

## 4. Senaryo üretimi ve CSV

### 4.1 CLI: `scenarios.batch`

```powershell
# Hazır eksenlerden CSV (tam çarpım) ve doğrulama
.\.venv\Scripts\python -m scenarios.batch --preset small --out artifacts/senaryolar.csv
.\.venv\Scripts\python -m scenarios.batch --check artifacts/senaryolar.csv

# Ağırlıklı örneklem (W7: --mode weighted --count 200; eski --weighted yalnız kısayoldur)
.\.venv\Scripts\python -m scenarios.batch --mode weighted --count 200 --seed 42 --out artifacts/senaryolar.csv
.\.venv\Scripts\python -m scenarios.batch --mode weighted --count 200 --weights-file artifacts/weights.json --out artifacts/senaryolar.csv

# Kendi eksenleriniz
.\.venv\Scripts\python -m scenarios.batch --speeds 0,20,40 --directions 0,90 --mass-fractions 0.5,1.0 --failures none,engine --out artifacts/senaryolar.csv
```

- `--mode factorial` (varsayılan) tüm eksen çarpımını üretir (güvenlik sınırı `--max-rows`,
  varsayılan 200000); `--mode weighted --count N` ağırlıklı örneklemdir.
- CSV'de formül enjeksiyonu kaçışı ve satır bazlı doğrulama vardır (`--check`).
- Hatalı argüman (`--speeds abc`, okunamayan `--weights-file`) traceback değil `Hata: ...` +
  çıkış 2 verir; `--out` verilmezse dosya yazılmaz ve uyarı basılır.
- `probability` = üretim modeli olasılığıdır: açık faz listesinde toplam 1, otomatik faz
  çiziminde < 1.

### 4.2 Panel: Senaryo Listesi sekmesi

- **Senaryo Listesi Oluşturucu:** eksenleri girin, kombinasyon sayısı + süre tahminini görün;
  tam çarpım ya da ağırlıklı örneklem seçin; tanım paketi (`--defs-root` altındaki
  `*_run/autopilot_def.json`; `use_twin_commands`, `cruise_speedup`) seçin; `enqueue` açıkken
  parti doğrudan kuyruğa eklenir, kapalıyken `canceled` doğar (sonradan Değerlendirme
  sekmesinden başlatılabilir). `POST /api/batches/generate`, `POST /api/batches/estimate`.
- **CSV indir / yükle:** `POST /api/csv/export` ile üretilen CSV'yi indirin; CSV'yi
  `POST /api/batches/import` ile yükleyin (önizleme/şablon/hata raporu; hatalı satırlar
  satır numarasıyla raporlanır). Partinin CSV'si `GET /api/batches/<id>/csv`.
- **Varsayılan tanım paketi (panelsiz):** panelin yeni partilerde kullanacağı varsayılan
  `autopilot_def`/`aircraft_def`/`options` değerlerini kuyruğa yazın:

```powershell
# Önce doğrula (--dry-run), sonra uygula (--yes)
.\.venv\Scripts\python -m engine.tools set-default-def --queue artifacts/w6_queue/queue.sqlite3 --autopilot-def artifacts/w5_chain/artifacts/gen2_run/autopilot_def.json --dry-run
.\.venv\Scripts\python -m engine.tools set-default-def --queue artifacts/w6_queue/queue.sqlite3 --autopilot-def artifacts/w5_chain/artifacts/gen2_run/autopilot_def.json --yes
.\.venv\Scripts\python -m engine.tools set-default-def --queue artifacts/w6_queue/queue.sqlite3 --autopilot-def artifacts/w5_chain/artifacts/gen2_run/autopilot_def.json --aircraft-def artifacts/w5_chain/artifacts/gen2_run/aircraft_def.json --options '{"use_twin_commands": true, "cruise_speedup": 1.0}' --yes
```

`--autopilot-def` ve `--aircraft-def` dosyaları doğrulanır; `--options` bir JSON nesnesidir
(ör. `'{"cruise_speedup": 2.0}'`). Paket tabanı kuyruğun mevcut varsayılanıdır
(`get_default_def`), dosyalar ilgili bloğu değiştirir.

- **Panelsiz kuyruğa ekleme:** `engine.tools enqueue-csv --csv FILE --label ETIKET [seçenekler]`
  ve `engine.tools enqueue-generate --label ETIKET [eksen seçenekleri]` (iki komutta da
  `--enqueue/--no-enqueue`, `--reuse/--no-reuse`, `--priority`, `--max-attempts`, `--seed`,
  `--autopilot-def`, `--aircraft-def`, `--use-twin-commands/--no-twin-commands`,
  `--cruise-speedup`, `--json`). `--no-enqueue` yeni işleri aynı işlemde `canceled` ekler
  (`pending=0`; reuse edilen `done` işler `done` kalır).

**Ortak kural:** kuyruğu değiştiren `engine.tools` komutları (`job cancel/retry`,
`batch cancel/retry-failed/delete/notes`, `vacuum`, `set-default-def`, `purge`,
`prune-telemetry`) `--dry-run` (yalnız rapor) ya da `--yes` (uygula) ikilisinden birini
zorunlu ister; `--json` makine okur çıktı verir. `audit --older-than-days N` için `--yes`
zorunludur (dry-run yoktur; `--yes` olmadan silmez). Hatalar stderr'e `Hata: ...` olarak
basılır ve çıkış kodu **2**'dir; uygulanan mutasyonlar `audit` tablosuna aktör `cli` ile
yazılır.

---

## 5. Motor işçisi (`engine.worker`)

Motor ayrı bir süreçtir; tek ortak noktası kuyruk dosyası ve koşum köküdür. Panel kapansa da
çalışır; istenildiği kadar işçi açılabilir.

```powershell
# Sürekli işçi (5 Tier-1 süreç, kalıcı havuz, başarısız işler için telemetri)
.\.venv\Scripts\python -m engine.worker --queue artifacts/w6_queue/queue.sqlite3 --runs-dir artifacts/w6_runs --workers 5 --chunk 10 --telemetry-mode failed --pool-mode auto

# Kuyruk boşalınca çık (drain-and-exit) + W7 ilerleme/log/durdurma
.\.venv\Scripts\python -m engine.worker --workers 5 --chunk 10 --once --cancel-poll 1 --telemetry-retention-days 14 --progress-interval 5 --log-file artifacts/w6_worker.log --stop-file artifacts/w6_worker.stop
```

### 5.1 Bayraklar

| Bayrak | Varsayılan | Anlam |
|--------|-----------|-------|
| `--queue PATH` | `EVO_QUEUE` ya da `artifacts/w6_queue/queue.sqlite3` | Kuyruk SQLite dosyası |
| `--runs-dir DIR` | `EVO_RUNS_DIR` ya da `artifacts/w6_runs` | Koşum çıktı kökü (`<batch>/summaries`, `telemetry`) |
| `--workers N` / `--chunk N` | `5` / `10` | Tier-1 işçi süreç sayısı / tek `claim`'de iş sayısı |
| `--poll S` / `--lease S` | `1.0` / `600` | Boş kuyruk bekleme aralığı / iş lease süresi |
| `--retry-delay S` / `--retry-max-delay S` | — / `300` | Başarısız işin ilk retry gecikmesi / üstel geri çekilme üst sınırı (`<=0` sınırsız) |
| `--aging S` | `3600` | Yaşlanan öncelik: her S sn'de +1 etkin öncelik (`<=0` kapalı) |
| `--pool-mode {auto,per_chunk,persistent}` | `auto` | `auto`: `workers>1` → kalıcı havuz; `per_chunk`: her parça yeni `Pool`; `persistent`: kalıcı havuz |
| `--no-isolate` | kapalı | Chunk-içi bisect retry kapalı (runner istisnası tüm grubu yeniden dener) |
| `--telemetry-mode {all,failed,first,none}` | `none` | Telemetri saklama kipi (`--telemetry` eski bayrağı `all` yapar) |
| `--telemetry-first N` / `--telemetry-gzip` | `1` / kapalı | `first` kipinde saklanacak ilk iş sayısı / kalan CSV'leri `.csv.gz` yap |
| `--telemetry-retention-days N` / `--telemetry-retention-interval S` | `0` (kapalı) / `3600` | Otomatik yaş temizliği: `runs_root/*/telemetry` altında N günden eski dosyaları worker başlarken ve boş döngüde her S sn'de siler |
| `--cancel-poll S` | `1.0` | Parça-içi kooperatif iptal gözcüsü yoklama aralığı (`<=0` kapalı) |
| `--heartbeat-interval S` | `10` | Uzun koşumda işçi kalp atışı aralığı (`<=0` kapalı) |
| `--progress-interval S` | `0` (kapalı) | Parça içinde ve beklemede periyodik ilerleme/ETA satırı |
| `--log-file PATH` | — | Tüm işçi çıktısını ve hata satırlarını dosyaya da yaz (ekran aynen sürer) |
| `--stop-file PATH` | — | Dosya belirdiğinde mevcut parçayı bitirip temiz çıkar (`reason=stopped`, çıkış 0) |
| `--once` / `--max-chunks N` / `--idle-exit S` | — / sınırsız / `0` | Boşalınca çık / en çok N parça / S sn boşta kalınca çık |
| `--worker-id ID` / `--quiet` | otomatik / kapalı | İşçi kimliği / ilerleme satırlarını basma (log dosyası yine yazılır) |

**Önizleme / kuru çalıştırma:** motorun kendisinde `--dry-run` yoktur (iş çeker ve koşar).
Başlamadan önce `engine.tools doctor`; kuyruğa yazmadan denemek için
`engine.tools enqueue-* --no-enqueue` (işler `canceled` eklenir) ve
`scenarios.batch --check`; parti/iş/bakım mutasyonlarını denemek için `--dry-run`;
plan önizlemesi için `orchestrator.cli run-gens --dry-run` kullanın.

### 5.2 İptal, telemetri, ilerleme, durdurma

- **Kooperatif iptal:** Panelden iş/parti iptali (`POST /api/jobs/<id>/cancel`,
  `POST /api/batches/<id>/cancel`) ya da `engine.tools job cancel --id N`,
  `engine.tools batch cancel --id <batch_id>`. Bekleyen iş anında `canceled` olur; koşan iş
  için `cancel_requested` işaretlenir, `--cancel-poll` gözcüsü `runs/<batch>/cancel/` altına
  işaret dosyası yazar ve runner sıradaki senaryoyu uçağa çıkmadan atlar (iş `canceled`,
  telemetrisi silinir). İptal uçuşlar arasında etkilidir; tek uçuşun ortasında kesilmez.
- **Telemetri:** `--telemetry-mode` ile hangi işlerin 100 Hz CSV'sinin saklanacağı seçilir.
  `--telemetry-retention-days` açıksa eski dosyalar otomatik silinir; ek olarak
  `engine.tools prune-telemetry --runs-root <DIR> --older-than-days N --dry-run` (önce
  adayları göster) ve `--yes` (sil) ya da panel `POST /api/telemetry/prune` kullanılabilir.
- **İlerleme + log:** `--progress-interval 5` her 5 sn'de parça içi ilerleme/ETA satırı basar;
  `--log-file artifacts/w6_worker.log` tüm çıktıyı (hatalar dahil) dosyaya da yazar.
- **Zarif durdurma:** Çalışan işçinin yanına `--stop-file artifacts/w6_worker.stop` verin;
  dosya belirdiğinde işçi mevcut parçayı bitirip temiz çıkar (çıkış 0). Durdurma dosyasını
  kaldırıp işçiyi yeniden başlatabilirsiniz. `Ctrl+C` çıkış kodu **130**'dur.
- **Hata yolları (W7/H12):** bozuk kuyruk/şema/dosya hatasında ham traceback yerine
  `Hata: ...` + çıkış **2**; geçici SQLite kilitlerinde (`database is locked`) kısa backoff'lu
  yeniden deneme, işçi düşmez.

---

## 6. İzleme

### 6.1 Panel sekmeleri

| Sekme | İçerik |
|-------|--------|
| **Panel** (Dashboard) | Kuyruk özeti/sayıları, işçi süreçleri (canlı/bayat kalp atışı), sistem/depolama kartı (kuyruk yolu, kökler, kimlik modu, telemetri disk kullanımı + budama), partiler ve ilerlemeleri (yüzde/ETA, hatalı/iptalli ayrımı; seçilen partileri toplu silme), **Son işlemler** (denetim kaydı) |
| **Senaryo Listesi** | Oluşturucu (eksenler, tahmin, tanım paketi), CSV dışa/içe aktarma (önizleme/şablon/hata raporu) |
| **Değerlendirme** | Parti seçici, metrik kartları + ağırlıklı metrik (kütle), RCA, outcome dağılımı, 5 boyutlu kırılım (kova/RCA tıklayınca filtre), iki parti karşılaştırması, filtrelenebilir/sayfalanabilir iş tablosu (seçilenleri toplu retry/iptal), **iş detayı** (senaryo, özet, telemetri grafiği, aksiyonlar) ve dışa aktarma (JSON / Kırılım CSV / İşler CSV / Karşılaştırma CSV; telemetri CSV) |
| **Kuyruk** | Tüm işler: durum/outcome/parti/altyapı/yeniden kullanım filtreleri, arama, sayfalama, iş aksiyonları (iptal, retry, sil) |
| **Kullanıcılar** (yalnız admin) | Kullanıcı ekleme, rol/parola değiştirme, silme, oturum geçersizleştirme (`GET/POST /api/users`) |

### 6.2 API uçları (W7 ekleri dahil)

- `GET /api/health` (public), `GET /api/me` (rol + `expires_at`), `POST /api/login`, `POST /api/logout`.
- `GET /api/state` (kuyruk, işçiler, partiler, son denetim), `GET /api/storage` (disk/telemetri kullanımı), `GET /api/defaults`.
- `GET /api/audit?limit=&action=&actor=` — eylem/aktör filtresi.
- `GET /api/jobs?status=&outcome=&search=&batch_id=&infra_failure=&reused=&limit=&offset=`.
- `GET /api/batches/<id>/jobs?status=&outcome=&search=&limit=&offset=&order=`,
  `GET /api/batches/<id>/evaluation?rows_limit=&rows_offset=`, `/breakdown`, `/csv`,
  `GET /api/compare?a=<id>&b=<id>`.
- `POST /api/batches/generate|import|estimate`, `POST /api/csv/export`,
  `POST /api/batches/<id>/retry-failed|cancel|delete`, `POST /api/batches/<id>/notes`.
- `GET /api/jobs/<id>`, `GET /api/jobs/<id>/telemetry` (JSON) ve
  `GET /api/jobs/<id>/telemetry?format=csv` (ham CSV indirme); `POST /api/jobs/<id>/retry|cancel`,
  `DELETE /api/jobs/<id>` (terminal iş silme, audit'li).
- `GET/POST /api/users` (admin), `POST /api/telemetry/prune`.

### 6.3 Panelsiz izleme (`engine.tools`)

```powershell
.\.venv\Scripts\python -m engine.tools stats --queue artifacts/w6_queue/queue.sqlite3 --json
.\.venv\Scripts\python -m engine.tools workers --queue artifacts/w6_queue/queue.sqlite3 --stale-s 30
.\.venv\Scripts\python -m engine.tools jobs --queue artifacts/w6_queue/queue.sqlite3 --status failed --limit 20 --order desc
.\.venv\Scripts\python -m engine.tools jobs --queue artifacts/w6_queue/queue.sqlite3 --infra-failure 1 --reused 0 --json
.\.venv\Scripts\python -m engine.tools audit --queue artifacts/w6_queue/queue.sqlite3 --limit 50 --action batch.generate --actor admin
.\.venv\Scripts\python -m engine.tools audit --queue artifacts/w6_queue/queue.sqlite3 --export artifacts/audit_export.json
```

`stats` insan çıktısında `infra_failures`, `oldest_pending_age_s`, `avg_max_g`, `done_last_60s`
gibi alanlar da bulunur; `--json` makine okur tam çıktıyı verir. `jobs` süzgeçleri:
`--status`, `--outcome`, `--batch B`, `--search METIN` (`%`/`_` düz karakter), `--infra-failure 0|1`,
`--reused 0|1`, `--limit`, `--offset`, `--order asc|desc`. `workers` bayat eşiği `--stale-s`
(varsayılan 30 sn). CLI mutasyonlarının audit aktörü `cli`'dir.

---

## 7. Değerlendirme, karşılaştırma, dışa aktarma

- **Panel (Değerlendirme sekmesi):** Parti seçin → metrikler, RCA, outcome dağılımı, kırılım
  kovaları (tıklanabilir), iş tablosu (sayfa boyutu/sıralama/arama). Bir işe tıklayınca detay
  açılır: senaryo, `flight_summary`, telemetri grafiği; `&job=<id>` derin bağlantısı
  paylaşılabilir. Aksiyonlar: iş retry/cancel/delete (rolüne göre).
- **Dışa aktarma paketi:** "Değerlendirmeyi indir" menüsünden JSON / Kırılım CSV / İşler CSV /
  Karşılaştırma CSV; iş detayından "Telemetri CSV indir" (`GET /api/jobs/<id>/telemetry?format=csv`).
  API doğrudan kullanılacaksa: `/api/batches/<id>/evaluation`, `/breakdown`, `/compare?a=&b=`.
- **İki parti karşılaştırma:** Panelde A/B seçimi; CLI'da
  `scripts/w7_batch.py --compare-with-batch <eski_batch_id>` aynı kuyrukta yeni koşuyu
  karşılaştırır ve `..._compare.json` yazar.
- **W7 A/B toplu koşusu:** `scripts/w7_batch.py` sabit 90 senaryoluk `W7_AXES` setini taze
  uçuşlarla koşar (`--reuse` kapalı). Ayrıntı ve parametreler: [scripts/README.md](../scripts/README.md).

---

## 8. Bakım

```powershell
# Yedek (SQLite online backup; WAL güvenli) — DIR/queue-<YYYYmmdd-HHMMSS>.sqlite3 yazar
.\.venv\Scripts\python -m engine.tools backup --queue artifacts/w6_queue/queue.sqlite3 --out artifacts/backups

# Veritabanını sıkıştır (boş alanı geri kazan): önce rapor, sonra uygula
.\.venv\Scripts\python -m engine.tools vacuum --queue artifacts/w6_queue/queue.sqlite3 --dry-run
.\.venv\Scripts\python -m engine.tools vacuum --queue artifacts/w6_queue/queue.sqlite3 --yes

# Eski/terminal partileri temizle: önce adayları gör, sonra sil
.\.venv\Scripts\python -m engine.tools purge --queue artifacts/w6_queue/queue.sqlite3 --older-than-days 7 --runs-root artifacts/w6_runs --dry-run
.\.venv\Scripts\python -m engine.tools purge --queue artifacts/w6_queue/queue.sqlite3 --older-than-days 7 --runs-root artifacts/w6_runs --yes

# Eski telemetri dosyaları (kuyruk gerekmez; .csv, .csv.gz, .flight_result.json)
.\.venv\Scripts\python -m engine.tools prune-telemetry --runs-root artifacts/w6_runs --older-than-days 14 --dry-run
.\.venv\Scripts\python -m engine.tools prune-telemetry --runs-root artifacts/w6_runs --older-than-days 14 --yes

# Denetim kaydı: dışa aktar (.csv ya da .json) / eski kayıtları temizle (--yes zorunlu)
.\.venv\Scripts\python -m engine.tools audit --queue artifacts/w6_queue/queue.sqlite3 --export artifacts/audit_export.json
.\.venv\Scripts\python -m engine.tools audit --queue artifacts/w6_queue/queue.sqlite3 --older-than-days 90 --yes

# Tekil parti/iş işlemleri (mutasyonlar --dry-run ya da --yes ister)
.\.venv\Scripts\python -m engine.tools batch notes --queue artifacts/w6_queue/queue.sqlite3 --id <batch_id> --notes "not" --yes
.\.venv\Scripts\python -m engine.tools batch retry-failed --queue artifacts/w6_queue/queue.sqlite3 --id <batch_id> --status failed --yes
.\.venv\Scripts\python -m engine.tools batch delete --queue artifacts/w6_queue/queue.sqlite3 --id <batch_id> --yes
.\.venv\Scripts\python -m engine.tools job retry --queue artifacts/w6_queue/queue.sqlite3 --id 12 --yes
```

- **Kuru çalıştırma:** `purge`/`prune-telemetry` `--dry-run` ile yalnız adayları listeler;
  `audit --older-than-days N` için `--yes` zorunludur (dry-run yoktur).
- **Migration yedeği:** kuyruk `w6_queue/1` ya da `/2` ise açılışta `w6_queue/3`'e yükseltilir;
  öncesinde `<kuyruk>.bak-<sürüm>-<zaman>` yedeği alınır ve
  `Kuyruk <not> yükseltildi (yedek: ...)` satırı basılır. Bilinmeyen/daha yeni şema sürümü
  reddedilir — eski kodla açmayın.
- **Bakım sırası:** mümkünse işçileri `--stop-file` ile durdurun (ya da `--once` bitmesini
  bekleyin) → `backup` → `vacuum`/`purge`/`prune-telemetry` → gerekirse `doctor`.
- **Varsayılan tanım paketi:** `engine.tools set-default-def` (bkz. §4.2).
- **Panelsiz iş iptal/retry:** `job cancel --id`, `job retry --id`, `batch cancel --id`,
  `batch retry-failed --id [--status failed|canceled|both]`, `batch delete --id`.
- **İşçi/iş listesi:** `workers`, `jobs` (filtreler §6.3'te).

---

## 9. Sorun giderme

| Belirti | Çözüm |
|---------|-------|
| `jsbsim` yüklenemedi / `ModuleNotFoundError` | `.\.venv\Scripts\python -m pip install -e ".[sim]"`; doğrulama `engine.tools doctor`. Panel/`engine.tools` jsbsim'siz çalışır, gerçek uçuş çalışmaz. |
| Port dolu / izin (`WinError 10013`, `EADDRINUSE`) | `--port 8766` ya da `--port 0`; 1024 altı portlar için yönetici izni gerekir; portu tutan süreci kapatın. Panel `Hata: 127.0.0.1:<port> kullanılamıyor ... --port ile başka port deneyin` basar. |
| `401` | Users modunda giriş yapılmamış/oturum süresi dolmuş (`auth_required: true`). Tarayıcıdan giriş; API'de `POST /api/login` çerezi; token modunda `X-Admin-Token: <token>`. `--session-hours` süresini artırın ya da yeniden giriş yapın. |
| `403` | Rol yetkisi yetersiz: `viewer` yalnız GET; `operator` silme/kullanıcı yönetimi yapamaz; `admin` gerekir. `GET /api/me` ile rolünüzü doğrulayın. |
| Kullanıcı silindi/rolü düştü ama erişim sürüyor | W7'den itibaren her istekte kullanıcı/rol dosyadan tazelenir; eski çerez sonraki istekte reddedilir. Yine de tüm oturumları kapatmak için `admin.auth rotate-secret --file <users.json>`. |
| `--users-file` bulunamadı / panel açılmadı | `python -m admin.auth add-user --file <dosya> --user admin --role admin`; dosya yolunu ve izinleri kontrol edin; bozuk JSON'u yedekten dönün. |
| Kullanıcı dosyası bozuk | Panel/CLI açık hata verir; JSON'u doğrulayın, bozuk dosyayı yeniden oluşturun (`add-user` yeni dosya + `session_secret` üretir) ya da yedekten dönün. |
| `database is locked` / kuyruk kilitli | Başka işçi/panel/araç yazıyor; kısa süre sonra tekrar deneyin. Bakım öncesi işçileri `--stop-file` ile durdurun; ağ/OneDrive paylaşımı yerine yerel disk kullanın; `doctor` ile `integrity_check`. |
| Şema uyumsuzluğu | `w6_queue/1` ve `/2` otomatik yükseltilir (`.bak-<sürüm>-<zaman>` yedeğiyle). Bilinmeyen sürüm açık hatayla reddedilir: depoyu güncelleyin ya da yedekten dönün. |
| TLS sertifika hatası | `--ssl-cert` + `--ssl-key` birlikte, PEM, anahtar sertifikaya ait, süresi geçerli olmalı. `python -m admin.tls check --cert cert.pem --key key.pem`; yeniden üretmek için `python -m admin.tls gen --out-dir <dizin>` (`openssl` PATH'te olmalı). |
| `run-gens` "gen_000'dan başlıyor" uyarısı | Kökte önceki koşum var; her çağrı gen_000'dan başlar ve mevcut paketlerin üzerine yazar. `--resume` ertelendi (multigen durum saklamıyor); yeni koşu için ayrı `--root` kullanın. |

---

## 10. Komut hızlı başvuru

| Amaç | Komut |
|------|-------|
| Tanı | `PY -m engine.tools doctor [--queue Q] [--runs-root R] [--json]` |
| Sürüm | `PY -m orchestrator.cli --version` (tüm CLI'larda `--version`) |
| Kullanıcı ekle / parola / secret | `PY -m admin.auth add-user|set-password|rotate-secret|list-users [--with-last-login]` |
| Panel (açık / token / users / TLS) | `PY -m admin.server --port 8765 [--token S] [--users-file U --ssl-cert C --ssl-key K]` |
| TLS yardımcısı | `PY -m admin.tls gen|check ...` |
| Senaryo CSV | `PY -m scenarios.batch --preset small --out senaryolar.csv` / `--mode weighted --count 200` / `--check` |
| Varsayılan tanım | `PY -m engine.tools set-default-def --queue Q --autopilot-def F [--aircraft-def F] [--options JSON]` |
| Kuyruğa ekle (panelsiz) | `PY -m engine.tools enqueue-csv|enqueue-generate ...` |
| Motor | `PY -m engine.worker --workers 5 --chunk 10 --telemetry-mode failed [--progress-interval 5 --log-file L --stop-file S]` |
| İstatistik / işçiler / işler | `PY -m engine.tools stats [--json]` · `workers` · `jobs [filtreler]` |
| İş/parti işlemleri | `PY -m engine.tools job cancel|retry --id N --yes` · `batch cancel|retry-failed|delete|notes --id ID ... --yes` |
| Denetim | `PY -m engine.tools audit [--limit N --action X --actor Y --export F --older-than-days N --yes]` |
| Yedek / bakım | `PY -m engine.tools backup --queue Q --out DIR` · `vacuum --queue Q --yes` · `purge ... --yes` · `prune-telemetry ... --yes` |
| Demo / A/B betikleri | `PY scripts/w6_demo.py` · `PY scripts/w63_demo.py` · `PY scripts/w7_batch.py --label ... --compare-with-batch ID` |
| Zamanlanmış gece koşusu | `PY -m orchestrator.cli run-gens --n 30 --count 20 --seed 43 --root <yeni-dizin> --max-minutes 180 --no-early-stop` (bkz. aşağıdaki not); süreler `<root>/epoch_times.json` |

### Zamanlanmış / gece koşusu notu (G13)

`run-gens` her çağrıda gen_000'dan başlar ve çıktıları `--root` altına yazar. Windows Görev
Zamanlayıcısı'nda her gece yeni bir kök dizinle çalıştırma örneği:

```powershell
$root = "artifacts/night_$(Get-Date -Format 'yyyyMMdd')"
.\.venv\Scripts\python -m orchestrator.cli run-gens --n 5 --count 20 --seed 43 --root $root
# Zamanlanmış görev: schtasks /Create /SC DAILY /ST 02:00 /TN "evo_plane nightly" /TR "powershell -NoProfile -Command \"cd C:\yol\evo_plane; .\.venv\Scripts\python -m orchestrator.cli run-gens --n 5 --count 20 --seed 43 --root artifacts/night_$(Get-Date -Format yyyyMMdd)\""
```

Kaldığı yerden sürdürme (`--resume`) `orchestrator.multigen` durum saklamadığı için
**ertelendi**; mevcut bir `--root` üzerinde ikinci kez `run-gens` çalıştırmak gen_000
paketlerinin üzerine yazar ve CLI bunun için uyarı basar.

**W8 notları:** (a) `run-gens` tabanı (gen_000) artık varsayılan olarak twin-real
koşar (evrilmiş nesillerle aynı mod); eski fallback tabanı için `--base-fallback`.
(b) Plateau erken duruşu varsayılan açıktır; `--no-early-stop` ile planlanan `--n`
neslin tamamı koşturulur. (c) Her neslin duvar süresi `<root>/epoch_times.json`
dosyasına her turda yazılır (`epochs[].wall_s`, `run_wall_s`, `gradient_wall_s`,
`total_wall_s`); zincir sonunda `<root>/run_generations_report.json` düşer ve CLI
`Nesil süreleri` satırını basar. (d) HTML oynatıcı: `python -m timelapse.build
--from-run <root>/artifacts/gen0_run --from-run ... --from-run <root>/artifacts/genN_run --out artifacts/preview_w8`
— etiket `Gen g · s · süre X,X sn` biçiminde süreyi gösterir.
