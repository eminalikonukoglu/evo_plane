# admin — Yönetim Paneli (W6)

**Motor süreçlerinden ayrı** çalışan HTTP paneli: kuyruk dosyasını okur/yazar,
uçuş koşmaz. Sahiplik: **A1** (`contracts/OWNERSHIP.toml`).

```powershell
python -m admin.server --queue artifacts\w6_queue\queue.sqlite3 --runs-root artifacts\w6_runs --port 8765
# tarayıcı: http://127.0.0.1:8765/     (motor ayrı terminalde: python -m engine.worker ...)
```

| Bayrak | Anlam |
|--------|-------|
| `--queue PATH` | Kuyruk SQLite dosyası (yoksa oluşturulur + varsayılan tanım paketi yazılır) |
| `--host` / `--port` | Dinleme adresi (varsayılan `127.0.0.1:8765`; `--port 0` boş port) |
| `--token SIR` | Tek başına: tüm uçlar `X-Admin-Token` başlığı ya da `?token=` ister (eski davranış). `--users-file` ile birlikte: token da kabul edilir ve admin sayılır (audit aktörü `token`). |
| `--users-file PATH` | Kullanıcı JSON dosyası (`admin.auth`); verilirse **users modu**: oturum çerezi ile giriş, roller (`admin`/`operator`/`viewer`). Dosya yok/bozuksa açılışta hata. |
| `--session-hours S` | Oturum çerezi geçerliliği (varsayılan `12` saat; `Max-Age = S×3600`). |
| `--ssl-cert FILE` / `--ssl-key FILE` | TLS (birlikte verilmeli; TLS 1.2+). Verilirse URL `https://` olur, oturum çerezlerine `Secure` eklenir. |
| `--runs-root DIR` | Telemetri yedeği için koşum çıktı kökü |
| `--stale-s S` / `--open` / `--verbose` | İşçi kalp atışı bayat eşiği / tarayıcıyı aç / HTTP günlüğü |
| `--defs-root DIR` | Tanım paketi keşfi kökü (varsayılan `artifacts`; `*_run/autopilot_def.json` + `aircraft_def.json` → `def_presets`) |

## Kimlik doğrulama ve roller (W6.3)

Üç mod vardır: `--users-file` yok + `--token` yok → **open** (eski açık localhost
davranışı); yalnız `--token` → **token** (eski davranış); `--users-file` → **users**
(`--token` ayrıca verilirse token da admin sayılır).

- **users modu public uçlar:** `GET /` (HTML iskeleti; veri içermez), `GET /api/health`,
  `POST /api/login`, `POST /api/logout`. Diğer `/` ve `/api/*` istekleri geçerli
  `evo_admin_session` çerezi ister; yoksa `401 {"error": "yetkisiz: giriş gerekli",
  "auth_required": true}`. `GET /api/me` → `auth_mode`, `username`, `role`,
  `can_write`, `can_delete`, `can_admin`.
- **Roller:** `viewer` yalnız GET (CSV/telemetri indirme dahil); `operator` tüm GET +
  `POST /api/batches/{generate,import,estimate}`, `/api/csv/export`,
  `/api/batches/<id>/{retry-failed,cancel}`, `/api/jobs/<id>/{retry,cancel}`,
  `/api/queue/retry-failed`; `admin` hepsi. `POST /api/batches/<id>/delete` yalnız
  admin (operator → `403 "bu işlem için admin rolü gerekli"`; viewer'ın GET dışı
  istekleri → `403 "bu işlem için yetki yok (rol: viewer)"`). Tablo: `server.py`
  içindeki `_ROLE_POLICY`. `X-Admin-Actor` yalnız open/token modunda dikkate alınır.
- **Giriş/çıkış:** `POST /api/login {"username","password"}` → `200 {"ok": true,
  "username", "role"}` + `Set-Cookie: evo_admin_session=<imza>; HttpOnly;
  SameSite=Strict; Path=/; Max-Age=…` (TLS'te `; Secure`); hatalı bilgi `401
  "kullanıcı adı veya parola hatalı"`. `POST /api/logout` → `{"ok": true}` +
  `Max-Age=0`. Audit: `auth.login` (`detail="giriş"`), `auth.logout`
  (`detail="çıkış"`). Oturum imzası istemcide taşınır (stateless): logout yalnız
  tarayıcı çerezini siler; eski çerez süresi dolana kadar teknik olarak geçerlidir.
- **Kullanıcı dosyası:** `{"version": 1, "session_secret": "<64 hex>", "users":
  [{"username","role","salt","hash","iterations","created_at"}]}`; parolalar
  PBKDF2-HMAC-SHA256 + rastgele tuz ile saklanır, dosya atomik yazılır. Kullanıcı adı
  `[A-Za-z0-9_.-]{1,40}`, parola en az 6 karakter.
- **Arayüz:** sayfa açılışta `/api/me` çağırır; 401 + `auth_required` ise giriş
  katmanı (`#login-overlay`, `#login-user`, `#login-pass`, `#login-btn`, `#login-err`)
  gösterilir. Header'da `#who` (kullanıcı · rol / `açık mod` / `token`) ve `#btn-logout`
  (yalnız users modu) bulunur. `viewer` rolünde yazma/silme kontrolleri gizlenir ve
  "salt-okunur rol" bilgi satırı (`#ro-note`) görünür; oturum düşerse otomatik
  yenileme veri çekmeden durur ve giriş katmanı yeniden açılır.

```powershell
# kullanıcı ekle (parola sorulur; --password ile de verilebilir, --iterations N)
python -m admin.auth add-user --file artifacts\w6_admin\users.json --user ayse --role admin
python -m admin.auth list-users --file artifacts\w6_admin\users.json   # hash/salt yok
python -m admin.auth set-role --file artifacts\w6_admin\users.json --user ayse --role operator
python -m admin.auth remove-user --file artifacts\w6_admin\users.json --user ayse
# panel (TLS örneği)
python -m admin.server --queue artifacts\w6_queue\queue.sqlite3 --users-file artifacts\w6_admin\users.json --ssl-cert cert.pem --ssl-key key.pem
```

## Dosyalar

| Dosya | İçerik |
|-------|--------|
| `server.py` | `AdminApp` (HTTP'den bağımsız yönlendirme + uçlar), `_AdminHandler` (`BaseHTTPRequestHandler`), `create_server(...)` (isteğe bağlı TLS), `default_def_bundle()`, `main()`. `ThreadingHTTPServer`, gövde sınırı 32 MB, `safe_name` ile telemetri yolu kısıtı. |
| `auth.py` | Kullanıcı dosyası (PBKDF2-HMAC-SHA256, atomik yazma), `verify_credentials`, imzalı oturum çerezi (`make_session_cookie`/`read_session_cookie`), roller (`ROLES`, `ROLE_ORDER`, `role_allows`) ve `python -m admin.auth` CLI. Yalnız stdlib. |
| `assets.py` | `ADMIN_HTML`: tek sayfa HTML + gömülü CSS/JS (vanilla, harici bağımlılık yok; `__TOKEN__` yer tutucusu open/token modunda doldurulur, users modunda HTML'e token gömülmez). Giriş katmanı, `#who`/`#btn-logout`, rol duyarlı kontroller. |
| `evaluation.py` | Saf fonksiyonlar: `weighted_metrics` (olasılık ağırlıklı oranlar), `breakdown` (boyut kovası kırılımı: rüzgâr hızı/yönü, kütle, arıza türü, başlangıç fazı), `compare_evaluations` (A/B + `deltas` = B − A). |

## Sekmeler

1. **Panel** — sayaç kartları (toplam, bekleyen, koşan, biten, hatalı/iptal,
   tam başarı, ort. max G, son 60 sn hız), engine tablosu (kalp atışı / canlı),
   partiler (ilerleme çubuğu, tam başarı, Değerlendir / CSV), **Son işlemler**
   kartı (`#audit-table`; `STATE.audit` denetim kaydı: zaman, aktör, işlem
   [`batch.generate`, `batch.import`, `batch.retry-failed`, `batch.cancel`,
   `batch.delete`, `job.retry`, `job.cancel`, `queue.retry-failed`], hedef,
   ayrıntı; en yeni üstte, boşsa "kayıt yok"). Header pill'lerinde
   `queue.infra_failures > 0` ise **altyapı şüpheli N** uyarısı.
2. **Senaryo Listesi** — **tanım paketi seçimi** (`#b-def-key`; `/api/defaults`
   `def_presets` + `defs_root`, ilk seçim `__default__`; seçenek metni
   `etiket · def_key · def_hash kısası`, seçim değişince `#b-def-info` autopilot /
   nesil / kaynak / options özetini gösterir ve `use_twin_commands` /
   `cruise_speedup` alanlarını preset options'ına çeker; kullanıcı bunları
   ezebilir → `options_override`). Eksen formu (hız, yön, kütle kesri, CG, arıza
   türleri, şiddet, başlangıç fazı), mod (tam çarpım / ağırlıklı örneklem),
   tohum, hazır seçimler; canlı kombinasyon + süre tahmini (≈0,44 uçuş/sn, 5 işçi);
   CSV indir; üret + kuyruğa ekle (ya da `enqueue=false` ile hazır parti; gövdede
   `def_key` + `options_override`, sonuç kutusunda seçilen tanımın etiketi /
   def_key'i ve `def_hash` kısası); CSV yükle (aynı `def_key` +
   `options_override` alanlarıyla; satır hataları raporu).
3. **Değerlendirme** — `metrics.evaluate` kartları + **Ağırlıklı tam başarı**
   (`weighted.full_success_rate`; olasılık kütlesi, ağırlıksız oran, ort ağırlıklı
   max G) + **Altyapı şüpheli** kartı (`infra_failures`; failure_reasons boş +
   max_g 0 → watchdog/istisna olabilir), RCA etiketleri, başarısızlık sebepleri,
   outcome dağılımı, **Kırılım** kartı (`/api/batches/<id>/breakdown`; boyut başına
   kova tablosu: n, Değ., Tam başarı, Ort. max G, ağırlıklı değer varsa
   Ağırlıklı), **sunucu taraflı filtrelenebilir + sayfalanmış tablo**
   (`GET /api/batches/<id>/jobs`: durum / outcome / arama [`#e-search`, 250 ms
   debounce] filtreleri sunucuya gider; sayfa başına 100 satır
   [`EVAL_PAGE.limit`]; `#e-rowcount` "başlangıç–bitiş / toplam iş", yüklenirken
   "yükleniyor…"; altta `#e-prev` "◀ Önceki" · `#e-page-info` "Sayfa N / M" ·
   `#e-next` "Sonraki ▶" — ilk sayfada Önceki, son sayfada Sonraki pasif;
   filtre değişince offset 0'a döner, otomatik yenilemede aynı partide mevcut
   sayfa korunur, offset ≥ toplam olursa 0'a çekilir; satır durumunda
   `iptal istendi` ve `altyapı?` rozetleri; `pending` → iptal, `running` →
   iptal iste butonu); satıra tıkla → iş detayı (senaryo alanları + `altyapı`
   satırı, başlıkta altyapı rozeti, `flight_summary` JSON'u, telemetri grafiği:
   İrtifa / AGL / Hız / Yük faktörü nz). **Parti karşılaştırma**: `Karşılaştır`
   select'i (aktif parti dışındakiler) + `⇄ Karşılaştır` → `/api/compare?a=&b=`
   tablosu (Satır | A | B | Fark (B−A); tam/yarı başarı ve değerlendirilen
   artışı yeşil, kaza /
   max G düşüşü yeşil). Parti aksiyonları: CSV, yeniden dene, bekleyenleri
   iptal et, sil.
4. **Kuyruk** — iş listesi (filtre/arama), satır başına retry/cancel/detay
   (`running` işte **iptal iste**; yanıt `cancel_requested` → "İptal istendi —
   motor parçayı bitirince uygular", `canceled` → "İptal edildi"), `iptal
   istendi` / `altyapı?` rozetleri, toplu "hatalı/iptalleri yeniden dene".
   Sayaç (`#q-count`): `/api/jobs` yanıtındaki `total` varsa
   "`gösterilen / total iş gösteriliyor`", yoksa eski metin.

Altyapı rozeti (`altyapı?`): `job.infra_failure` doğruysa (failure_reasons boş +
max_g 0) Değerlendirme tablosu, Kuyruk tablosu ve iş detayı başlığında görünür.

Hash yönlendirme: `#tab=eval&batch=<id>&job=<id>` doğrudan açılır.

## API (özet)

`GET /`, `/api/health`, `/api/me`, `/api/defaults` (`def_presets`, `defs_root`), `/api/state`
(`queue.infra_failures`, `audit`: son ~10 işlem en yeni önce — `id`, `at`,
`actor`, `action`, `target`, `detail`), `/api/audit?limit=` (`entries`),
`/api/jobs` (`total` = filtreye uyan toplam; sayfa uzunluğu `count`),
`/api/batches/<id>/jobs?status=&outcome=&search=&limit=&offset=&order=asc|desc`
(parti işleri sayfalanmış: `jobs`, `total`, `limit`, `offset`, `order`; `limit`
1..2000 varsayılan 200, `offset` ≥ 0; bilinmeyen parti 404, geçersiz
durum/outcome 400), `/api/jobs/<id>`, `/api/jobs/<id>/telemetry`,
`/api/batches`, `/api/batches/<id>/csv`, `/api/batches/<id>/evaluation`
(`infra_failures`, `weighted`; kartlar tüm işler üzerinden; `rows` sayfalanmış:
`rows_total`, `rows_offset`, `rows_limit` [varsayılan 500], `rows_truncated`;
satırlarda `cancel_requested`, `infra_failure`), `/api/batches/<id>/breakdown`
(boyut/kova kırılımı), `/api/compare?a=<id>&b=<id>` (A/B özetleri + `deltas` =
B − A);
`POST /api/login`, `/api/logout`, `/api/batches/estimate`, `/api/csv/export`, `/api/batches/generate`,
`/api/batches/import` (ikisinde isteğe bağlı `def_key`, `options_override`),
`/api/batches/<id>/{retry-failed,cancel,delete}`,
`/api/jobs/<id>/{retry,cancel}` (pending → `status: "canceled"`, running →
`status: "cancel_requested"`; done/failed/canceled → 409),
`/api/queue/retry-failed`.
### Değerlendirme uçları SQL agregasyonu (W6.3)

`/api/batches/<id>/evaluation` tüm iş satırlarını belleğe yüklemez: sayaçlar,
outcome, `infra_failures`, `max_g` ve ağırlıklı toplamlar SQL tarafında
(`store.evaluation_aggregates`), başarısızlık sebepleri `json_each` ile
(`store.failure_reason_counts`) hesaplanır; yalnız `done` özetleri
(`metrics.evaluate` için zorunlu), senaryo haritası (RCA bağlamı) ve istenen
`rows` sayfası okunur. `rows` SQL `LIMIT/OFFSET` sayfasıdır (`rows_limit`
1..5000, `rows_offset` ≥ 0; offset sınırsız), `rows_total` = `counts.total`,
`rows_truncated` = `rows_offset + len(rows) < rows_total`. Eski
`EVALUATION_MAX_ROWS = 250 000` sınırı kalktı: 250k üstü partilerde de
agregatlar ve son sayfalar eksiksizdir. `/api/batches/<id>/breakdown` SQL
kovalarından (`store.breakdown_aggregates`) üretilir; yanıt şekli aynıdır
(boyut + `label` + eski kova alanları: `key`, `n`, `evaluated`, `full_success`,
`partial_success`, `failure`, `full_success_rate`, `avg_max_g`,
`probability_sum`, `weighted_full_success_rate`). `/api/compare` yanıtı aynıdır
(`compare_evaluations`; gereksiz sayfa çekmemek için iki taraf da tek satırlık
sayfa ister, 404/400 davranışı korunur).

Tam tablo, CSV/kuyruk sözleşmeleri ve sınırlar: `docs/w6_queue_admin_report.md`.
Testler: `tests/test_admin_server.py` (gerçek HTTP), `tests/test_admin_auth.py`
(kullanıcı dosyası, oturum çerezi, roller, CLI, users/token/open modları, TLS),
`tests/test_admin_sql_eval.py` (SQL agregasyonlu evaluation/breakdown paritesi,
sayfalama, belleğe tam yükleme yapılmadığı spy testi, 3000 işlik büyük parti,
kova sınırları, compare).
