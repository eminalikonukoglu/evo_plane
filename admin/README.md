# admin — Yönetim Paneli (W6)

**Motor süreçlerinden ayrı** çalışan HTTP paneli: kuyruk dosyasını okur/yazar,
uçuş koşmaz. Sahiplik: **A1** (`contracts/OWNERSHIP.toml`).

```powershell
python -m admin.server --queue artifacts\w6_queue\queue.sqlite3 --runs-root artifacts\w6_runs --port 8765
# tarayıcı: http://127.0.0.1:8765/     (motor ayrı terminalde: python -m engine.worker ...)
```

| Bayrak | Anlam |
|--------|-------|
| `--queue PATH` | Kuyruk SQLite dosyası (varsayılan: `EVO_QUEUE` ortam değişkeni ya da `artifacts/w6_queue/queue.sqlite3`; yoksa oluşturulur + varsayılan tanım paketi yazılır) |
| `--host` / `--port` | Dinleme adresi (varsayılan `127.0.0.1:8765`; `--port 0` boş port). Port dolu/izin yoksa `Hata: 127.0.0.1:<port> kullanılamıyor … --port ile başka bir port deneyin` + çıkış kodu 2. |
| `--token SIR` | Tek başına: tüm uçlar `X-Admin-Token` başlığı ya da `?token=` ister (eski davranış). `--users-file` ile birlikte: token da kabul edilir ve admin sayılır (audit aktörü `token`). Token karşılaştırması `hmac.compare_digest` ile sabit zamanlıdır; HTML'e gömülen token güvenli kaçışla yazılır (`</script>` kaçırılır); `--verbose` günlüğünde `token=***` maskelenir. |
| `--users-file PATH` | Kullanıcı JSON dosyası (`admin.auth`); verilirse **users modu**: oturum çerezi ile giriş, roller (`admin`/`operator`/`viewer`). Dosya yok/bozuksa açılışta hata. Verilmezse `EVO_USERS_FILE` ortam değişkeni okunur. |
| `--session-hours S` | Oturum çerezi geçerliliği (varsayılan `12` saat; `0 < S ≤ 720` [30 gün]; `Max-Age = S×3600`). |
| `--ssl-cert FILE` / `--ssl-key FILE` | TLS (birlikte verilmeli; TLS 1.2+). Verilirse URL `https://` olur, oturum çerezlerine `Secure` eklenir. El sıkışma accept döngüsünde değil, kabul edilen bağlantının worker thread'inde zaman aşımıyla yapılır (yavaş TLS istemcisi sunucuyu bloke etmez). Sertifika bitişine <30 gün kaldıysa başlangıçta uyarı satırı basılır (`python -m admin.tls gen/check`). |
| `--runs-root DIR` | Telemetri yedeği ve `/api/storage` / `/api/telemetry/prune` kökü (varsayılan: `EVO_RUNS_DIR` ortam değişkeni ya da yok) |
| `--stale-s S` / `--open` / `--verbose` | İşçi kalp atışı bayat eşiği / tarayıcıyı aç / HTTP günlüğü |
| `--defs-root DIR` | Tanım paketi keşfi kökü (varsayılan `artifacts`; `*_run/autopilot_def.json` + `aircraft_def.json` → `def_presets`). Gizli dizinler (`.ile başlayan`) atlanır; keşif `os.walk` ile erken kesilir ve 5 sn TTL önbelleklidir. |
| `--version` | Sürüm (`importlib.metadata.version("evo-plane")`) basar ve çıkar |

## Kimlik doğrulama ve roller (W6.3)

Üç mod vardır: `--users-file` yok + `--token` yok → **open** (eski açık localhost
davranışı); yalnız `--token` → **token** (eski davranış); `--users-file` → **users**
(`--token` ayrıca verilirse token da admin sayılır).

- **users modu public uçlar:** `GET /` (HTML iskeleti; veri içermez), `GET /api/health`,
  `POST /api/login`, `POST /api/logout`. Diğer `/` ve `/api/*` istekleri geçerli
  `evo_admin_session` çerezi ister; yoksa `401 {"error": "yetkisiz: giriş gerekli",
  "auth_required": true}`. `GET /api/me` → `auth_mode`, `username`, `role`,
  `can_write`, `can_delete`, `can_admin`, `expires_at` (oturum çerezindeki `exp`;
  token/open modunda `null`).
- **Oturum doğrulaması (H01):** Her istekte kullanıcı dosyası taze okunur; çerezdeki
  kullanıcı adı `users` listesinde güncel kaydıyla eşleştirilir. Silinen kullanıcının
  çerezi anında `401` olur; rol değişikliği (düşürme/yükseltme) bir sonraki istekte
  geçerli olur. `POST /api/users {"action":"remove"|"set-role"|"set-password"}` ve
  dosyadan doğrudan değişiklikler de aynı şekilde yansır. `python -m admin.auth
  rotate-secret` (`session_secret` rotasyonu) tüm eski oturumları anında düşürür.
- **Roller:** `viewer` yalnız GET (CSV/telemetri indirme, `/api/storage` dahil);
  `operator` tüm GET + `POST /api/batches/{generate,import,estimate}`,
  `/api/csv/export`, `/api/batches/<id>/{retry-failed,cancel,notes}`,
  `/api/jobs/<id>/{retry,cancel}`, `/api/queue/retry-failed`; `admin` hepsi:
  `POST /api/batches/<id>/delete`, `GET|POST /api/users`, `DELETE /api/jobs/<id>`,
  `POST /api/telemetry/prune`. Admin uçları için operator →
  `403 "bu işlem için admin rolü gerekli"`; viewer'ın GET dışı istekleri →
  `403 "bu işlem için yetki yok (rol: viewer)"` (viewer `GET /api/users` → admin
  gerekli 403). Tablo: `server.py` içindeki `_ROLE_POLICY`. `X-Admin-Actor` yalnız
  open/token modunda dikkate alınır.
- **Gizleme (H39):** users modunda `viewer`/`operator` için `/api/state` içindeki
  `server.runs_root`, `server.defs_root` ve `default_def.autopilot_def` ile
  `/api/defaults` içindeki `defs_root`, tam tanım paketi (`bundle`: yalnız özet
  ad/aile/nesil) ve `def_presets[].source` maskelenir; `admin`/token/open modları
  tam ayrıntıyı görür. Telemetri okumalarında `run_dir` yalnız
  `runs_root.resolve()` altındaysa kullanılır (dışarıyı gösteren `run_dir` → 404).
- **Giriş/çıkış:** `POST /api/login {"username","password"}` → `200 {"ok": true,
  "username", "role"}` + `Set-Cookie: evo_admin_session=<imza>; HttpOnly;
  SameSite=Strict; Path=/; Max-Age=…` (TLS'te `; Secure`); hatalı bilgi `401
  "kullanıcı adı veya parola hatalı"`. `POST /api/logout` → `{"ok": true}` +
  `Max-Age=0`. Audit: `auth.login` (`detail="giriş"`), `auth.logout`
  (`detail="çıkış"`), başarısız girişler `auth.login_failed`
  (`actor=<denenen kullanıcı adı>`, `detail="hatalı kullanıcı adı veya parola"`).
  Oturum imzası istemcide taşınır (stateless): logout yalnız tarayıcı çerezini
  siler; eski çerez süresi dolana ya da kullanıcı silinip/rolü değiştirilip/sır
  döndürülene kadar geçerlidir.
- **Giriş hız sınırı (H09):** Kayan pencere (varsayılan 300 sn): kullanıcı adı
  başına 5, istemci IP'si başına 20 başarısız deneme. Eşik aşılınca doğru parolayla
  bile `429 {"error": "çok fazla başarısız giriş denemesi; …", "retry_after": N}` +
  `Retry-After: N` döner; başarılı giriş kullanıcı sayacını sıfırlar. `AdminApp`
  parametreleri: `login_max_failures`, `login_ip_max_failures`, `login_window_s`.
- **Kullanıcı yönetimi API'si (F05, yalnız users modu + admin):**
  `GET /api/users` → `{users: [{username, role, iterations, created_at}],
  auth_mode}`; `POST /api/users` gövdesi `{"action": "add"|"remove"|"set-role"|
  "set-password", ...}` (`add`: `username`, `password`, `role`; `remove`: `username`;
  `set-role`: `username`, `role`; `set-password`: `username`, `password`) → `200
  {ok: true, users: [...]}`. Hatalı alan/parola/rol `400`, bilinmeyen kullanıcı `404`.
  Audit: `user.add`, `user.remove`, `user.set-role`, `user.set-password` (actor =
  oturum kullanıcısı, target = kullanıcı adı; parola asla kayda yazılmaz). Açık/token
  modunda `400 "kullanıcı yönetimi bu sunucuda etkin değil (açık/token modu)"`.
- **Kullanıcı dosyası:** `{"version": 1, "session_secret": "<64 hex>", "users":
  [{"username","role","salt","hash","iterations","created_at"}]}`; `version` tam
  sayı `1` olmalı (`1.0`/`"1"`/`"1.0"` reddedilir). Parolalar PBKDF2-HMAC-SHA256 +
  rastgele tuz ile saklanır, dosya atomik yazılır. Kullanıcı adı
  `[A-Za-z0-9_.-]{1,40}`, parola en az **8** karakter, `iterations` 1..5 000 000.
- **HTTP sağlamlığı (H07/H08/H22/H25/H41):** Sorgu/gövde tamsayıları katı ayrıştırılır
  (regex + 64 bit aralık; `inf`, `1e400`, `1.9`, `1e3`, bool → `400` JSON). Gövde
  `Content-Length` katı doğrulanır (negatif/çoklu/geçersiz → `400`; `Transfer-Encoding`
  → `400`; JSON gövde sınırı 4 MB, içe aktarma 32 MB → `413`), gövde yalnız kimlik
  doğrulama + rol kontrolünden sonra okunur, tüketilmeyen gövdede bağlantı kapatılır
  (`Connection: close`). Gövde gönderen JSON uçları `Content-Type: application/json`
  ister (`415`), zorunlu gövdesi boş istekler `400` reddedilir; gövdesiz POST'lar
  (`logout`, `cancel`, `delete`, `retry`, `retry-failed`, `queue/retry-failed`)
  gövdesiz de çalışır. `Origin` başlığı bu sunucunun origin'i ya da yerel loopback
  (`127.0.0.1`/`localhost`/`[::1]`, aynı port) değilse `403`. Derin JSON →
  `400`; beklenmeyen iç hata → Türkçe `500` JSON + log (`evo.admin.server`). `HEAD`
  → gövdesiz `405` JSON + `Allow`, `OPTIONS` → `200` JSON + `Allow`, `PATCH` → JSON
  `404`. Soket zaman aşımı 30 sn.
- **Yeni uçlar (W7):**
  - `GET /api/jobs/<id>/telemetry?format=csv` → ham CSV (`text/csv; charset=utf-8`,
    `Content-Disposition: attachment; filename="telemetri_<safe_name>.csv"`,
    `X-Row-Count`); `.csv.gz` varsa açılmış CSV döner. Bozuk gzip/UTF-8/CSV → `422`
    Türkçe JSON; dosya yok → `404`; >64 MB (açılmış) → `413`. JSON biçimi (`format`
    yok/`json`) aynıdır; dosya tek geçişte okunur.
  - `POST /api/batches/<id>/notes` (operator) `{notes}` (en çok 2000 karakter) →
    `{ok: true, batch_id, notes}`; audit `batch.notes`.
  - `POST /api/batches/<id>/retry-failed` gövde opsiyonel
    `{"status": "failed"|"canceled"|"both"}` (varsayılan `both`; geçersiz `400`) →
    `{retried}`; audit `batch.retry-failed` `detail="<N> iş"`.
  - `GET /api/jobs` ve `GET /api/batches/<id>/jobs`: yeni `infra_failure=0|1`,
    `reused=0|1` filtreleri (ayrıca `true`/`false`; geçersiz `400`).
  - `DELETE /api/jobs/<id>` (admin): yalnız terminal (`done`/`failed`/`canceled`) iş
    silinir → `{deleted: true, job_id}`; yok `404`, terminal değil `409`; audit
    `job.delete` target `iş #<id>`.
  - `GET /api/storage` (viewer+): `{runs_root: str|null, telemetry_files,
    telemetry_bytes}` — `runs_root/*/telemetry/*` altındaki `.csv`, `.csv.gz`,
    `.flight_result.json` dosyaları.
  - `POST /api/telemetry/prune` (admin) `{older_than_days, dry_run}` →
    `engine.tools.prune_telemetry(runs_root, …)` sonucu (`candidates`, `deleted`,
    `freed_bytes`, `dry_run`, `runs_root`); `runs_root` yok/geçersiz veya
    `older_than_days` negatif/sonsuz ya da `dry_run` bool değilse `400`; audit
    `telemetry.prune` target `-` detail `"<gün> gün · dry_run=<bool> · <N> aday"`.
  - `GET /api/audit?limit=&action=&actor=` → `{entries}` (eylem/aktör süzgeci; limit
    süzgeç sonrası).
  - `POST /api/batches/import`: en çok `MAX_IMPORT_ROWS = 20000` veri satırı; üstü
    `413` (`{"max_rows", "rows"}`). `generate`/`import` gövdesinde `enqueue`/`reuse`
    gerçek `bool`, `seed ≥ 0`, `max_attempts` 1..1000, `priority` 64 bit; `def` ile
    `def_key` birlikte `400`. `enqueue=false` tek işlemde atomiktir
    (`create_batch(..., enqueue=False)`; yanıt `canceled` = `created.canceled`).
- **Arayüz:** sayfa açılışta `/api/me` çağırır; 401 + `auth_required` ise giriş
  katmanı (`#login-overlay`, `#login-user`, `#login-pass`, `#login-btn`, `#login-err`)
  gösterilir. Header'da `#who` (kullanıcı · rol / `açık mod` / `token`) ve `#btn-logout`
  (yalnız users modu) bulunur. `viewer` rolünde yazma/silme kontrolleri gizlenir ve
  "salt-okunur rol" bilgi satırı (`#ro-note`) görünür; oturum düşerse otomatik
  yenileme veri çekmeden durur ve giriş katmanı yeniden açılır.

```powershell
# --file verilmezse EVO_USERS_FILE ortam değişkeni ya da artifacts\w6_admin\users.json kullanılır.
# Kullanıcı ekle (parola iki kez sorulur; önerilen: parolayı borudan --password-stdin ile verin;
# --password geriye uyum için kalır ama komut geçmişine düşer; --iterations N)
"parola-en-az-8" | python -m admin.auth add-user --user ayse --role admin --password-stdin
python -m admin.auth list-users                      # hash/salt yok
python -m admin.auth list-users --with-last-login --queue artifacts\w6_queue\queue.sqlite3
python -m admin.auth set-role --user ayse --role operator
"yeni-parola-123" | python -m admin.auth set-password --user ayse --password-stdin
python -m admin.auth set-password --user ayse            # iki kez getpass sorar
python -m admin.auth rotate-secret                   # tüm eski oturum çerezleri anında geçersiz
python -m admin.auth remove-user --user ayse
python -m admin.auth --version                       # sürüm (evo-plane)
# TLS yardımcısı (G16): openssl yoksa açık Türkçe hata + rc 2
python -m admin.tls gen --out-dir artifacts\w6_tls --days 365 --cn localhost
python -m admin.tls check --cert artifacts\w6_tls\cert.pem --key artifacts\w6_tls\key.pem
# panel (TLS örneği; başlangıçta sertifika bitişi <30 günse uyarı basılır)
python -m admin.server --queue artifacts\w6_queue\queue.sqlite3 --users-file artifacts\w6_admin\users.json --ssl-cert artifacts\w6_tls\cert.pem --ssl-key artifacts\w6_tls\key.pem
python -m admin.server --version
```

`set-password` parola değişiminde yeni rastgele tuz üretir, iterasyonu korur (ya da
`--iterations N` ile değiştirir) ve `session_secret`'ı **değiştirmez**: mevcut
oturumlar parola değişimiyle tek başına düşmez; bunun için `rotate-secret` (veya
kullanıcıyı silip yeniden ekleme) gerekir. `--password-stdin` standart girdiden tek
satır okur (satır sonu kırpılır). Varsayılan yollar: `EVO_QUEUE` →
`artifacts/w6_queue/queue.sqlite3`, `EVO_RUNS_DIR` → (yok),
`EVO_USERS_FILE` → `artifacts/w6_admin/users.json`.

## Dosyalar

| Dosya | İçerik |
|-------|--------|
| `server.py` | `AdminApp` (HTTP'den bağımsız yönlendirme + uçlar), `_AdminHandler` (`BaseHTTPRequestHandler`), `create_server(...)` (isteğe bağlı TLS), `default_def_bundle()`, `main()`. `ThreadingHTTPServer`, gövde sınırı 32 MB, `safe_name` ile telemetri yolu kısıtı. |
| `auth.py` | Kullanıcı dosyası (PBKDF2-HMAC-SHA256, atomik yazma), `verify_credentials`, imzalı oturum çerezi (`make_session_cookie`/`read_session_cookie`), roller (`ROLES`, `ROLE_ORDER`, `role_allows`) ve `python -m admin.auth` CLI. Yalnız stdlib. |
| `assets.py` | `ADMIN_HTML`: tek sayfa HTML + gömülü CSS/JS (vanilla, harici bağımlılık yok; `__TOKEN__` yer tutucusu open/token modunda doldurulur, users modunda HTML'e token gömülmez). Giriş katmanı, `#who`/`#btn-logout`, rol duyarlı kontroller. |
| `tls.py` | G16 TLS yardımcısı: `python -m admin.tls gen --out-dir DIR [--days N] [--cn AD]` (`openssl` ile `cert.pem`+`key.pem`; yoksa Türkçe hata + rc 2) ve `check --cert F --key F` (PEM başlıkları, `ssl.SSLContext.load_cert_chain` ile anahtar uyumu, bitiş tarihi; <30 gün uyarısı). `expiry_warning()` sunucu başlangıcında da kullanılır. Yalnız stdlib. |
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

`GET /`, `/api/health`, `/api/me` (`expires_at` dahil), `/api/defaults` (`def_presets`,
`defs_root`), `/api/state` (`queue.infra_failures`, `server`: `runs_root`, `defs_root`,
`auth_mode`, `tls`, `token_required`, `flights_per_second_estimate`; `audit`: son ~10
işlem en yeni önce — `id`, `at`, `actor`, `action`, `target`, `detail`),
`/api/audit?limit=&action=&actor=` (`entries`),
`/api/jobs` (`total` = filtreye uyan toplam; sayfa uzunluğu `count`;
`infra_failure=0|1`, `reused=0|1`),
`/api/batches/<id>/jobs?status=&outcome=&search=&limit=&offset=&order=asc|desc&infra_failure=&reused=`
(parti işleri sayfalanmış: `jobs`, `total`, `limit`, `offset`, `order`; `limit`
1..2000 varsayılan 200, `offset` ≥ 0; bilinmeyen parti 404, geçersiz
durum/outcome/filtre 400),
`/api/jobs/<id>`, `DELETE /api/jobs/<id>` (admin, terminal iş),
`/api/jobs/<id>/telemetry?format=json|csv` (JSON: 500 satıra seyreltilmiş; CSV: ham
indirme), `/api/storage`, `/api/users` (admin, users modu),
`/api/batches`, `/api/batches/<id>/csv`, `/api/batches/<id>/notes`,
`/api/batches/<id>/evaluation` (`infra_failures`, `weighted`; **W12.6:**
`outcomes`/`weighted`/`max_g`/`metrics` yalnız `status='done' AND
COALESCE(infra_failure,0)=0` işlerden, `infra_failures`/`done`/`counts` tüm
işlerden; `rows` sayfalanmış: `rows_total`, `rows_offset`, `rows_limit`
[varsayılan 500], `rows_truncated`; satırlarda `cancel_requested`, `infra_failure`),
`/api/batches/<id>/breakdown` (boyut/kova kırılımı),
`/api/compare?a=<id>&b=<id>` (A/B özetleri + `deltas` = B − A);
`POST /api/login`, `/api/logout`, `/api/batches/estimate`, `/api/csv/export`,
`/api/batches/generate`, `/api/batches/import` (ikisinde isteğe bağlı `def_key`,
`options_override`; `enqueue`/`reuse` gerçek bool, `seed ≥ 0`, `max_attempts`
1..1000), `/api/batches/<id>/{retry-failed,cancel,delete,notes}` (`retry-failed`
opsiyonel `{"status": "failed"|"canceled"|"both"}`),
`/api/jobs/<id>/{retry,cancel}` (pending → `status: "canceled"`, running →
`status: "cancel_requested"`; done/failed/canceled → 409),
`/api/queue/retry-failed`, `/api/telemetry/prune` (admin), `/api/users` (admin).
`OPTIONS` her uçta `200` + `Allow`; `HEAD` `405` JSON + `Allow`; `PATCH` JSON `404`.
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
agregatlar ve son sayfalar eksiksizdir. **W12.6 (A3) infra semantiği:**
`infra_failure=1` işler uçuş sonucu sayılmaz; `evaluated`/`outcomes`/`max_g`/
`weighted`/`metrics` ve `/breakdown` kova sayaç-oran-max_g-ağırlıklı alanları
yalnız `status='done' AND COALESCE(infra_failure,0)=0` işleri kapsar
(`metrics.evaluate` ile aynı payda); `infra_failures`, `counts.done` ve `rows`
tüm işlerdir; kovada `n` ve `probability_sum` tüm işleri sayar.
`done_summaries` de infra hariç geçerli `done` özetlerini döndürür;
`admin/evaluation.py` (`weighted_metrics`, `breakdown`) aynı semantiği satır
tabanlı yolda uygular. `/api/batches/<id>/breakdown` SQL
kovalarından (`store.breakdown_aggregates`) üretilir; yanıt şekli aynıdır
(boyut + `label` + eski kova alanları: `key`, `n`, `evaluated`, `full_success`,
`partial_success`, `failure`, `full_success_rate`, `avg_max_g`,
`probability_sum`, `weighted_full_success_rate`). `/api/compare` yanıtı aynıdır
(`compare_evaluations`; gereksiz sayfa çekmemek için iki taraf da tek satırlık
sayfa ister, 404/400 davranışı korunur).

Tam tablo, CSV/kuyruk sözleşmeleri ve sınırlar: `docs/w6_queue_admin_report.md`.
Testler: `tests/test_admin_server.py` (gerçek HTTP + W7 uçları: telemetri CSV,
notlar, retry-failed status, infra_failure/reused filtreleri, DELETE iş, depolama/
budama, audit süzgeci, keşif önbelleği, içe aktarma satır sınırı),
`tests/test_admin_auth.py` (kullanıcı dosyası, oturum çerezi, roller, CLI,
set-password/rotate-secret/list-users --with-last-login, users/token/open modları,
TLS), `tests/test_admin_users_api.py` (kullanıcı CRUD + `user.*` audit + H01 oturum
geçersizleştirme + H39 maskeleme + rollü silme/budama), `tests/test_admin_security.py`
(H07 katı tamsayı, H08 gövde başlıkları/ham soket, H09 hız sınırı 429, H22 derin
JSON, H25 Content-Type/Origin, H38 token kaçışı/log maskeleme, H41 HEAD/OPTIONS,
CLI dostu hatalar/`--version`/ortam değişkenleri/TLS bitiş uyarısı),
`tests/test_admin_tls.py` (`admin.tls gen/check`, bitiş uyarısı),
`tests/test_admin_sql_eval.py` (SQL agregasyonlu evaluation/breakdown paritesi,
sayfalama, belleğe tam yükleme yapılmadığı spy testi, 3000 işlik büyük parti,
kova sınırları, compare).
