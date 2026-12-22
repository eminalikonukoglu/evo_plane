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
| `--token SIR` | Verilirse tüm uçlar `X-Admin-Token` başlığı ya da `?token=` ister |
| `--runs-root DIR` | Telemetri yedeği için koşum çıktı kökü |
| `--stale-s S` / `--open` / `--verbose` | İşçi kalp atışı bayat eşiği / tarayıcıyı aç / HTTP günlüğü |
| `--defs-root DIR` | Tanım paketi keşfi kökü (varsayılan `artifacts`; `*_run/autopilot_def.json` + `aircraft_def.json` → `def_presets`) |

## Dosyalar

| Dosya | İçerik |
|-------|--------|
| `server.py` | `AdminApp` (HTTP'den bağımsız yönlendirme + uçlar), `_AdminHandler` (`BaseHTTPRequestHandler`), `create_server(...)`, `default_def_bundle()`, `main()`. `ThreadingHTTPServer`, gövde sınırı 32 MB, `safe_name` ile telemetri yolu kısıtı. |
| `assets.py` | `ADMIN_HTML`: tek sayfa HTML + gömülü CSS/JS (vanilla, harici bağımlılık yok; `__TOKEN__` yer tutucusu sunucuda doldurulur). |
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

`GET /`, `/api/health`, `/api/defaults` (`def_presets`, `defs_root`), `/api/state`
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
`POST /api/batches/estimate`, `/api/csv/export`, `/api/batches/generate`,
`/api/batches/import` (ikisinde isteğe bağlı `def_key`, `options_override`),
`/api/batches/<id>/{retry-failed,cancel,delete}`,
`/api/jobs/<id>/{retry,cancel}` (pending → `status: "canceled"`, running →
`status: "cancel_requested"`; done/failed/canceled → 409),
`/api/queue/retry-failed`.
Tam tablo, CSV/kuyruk sözleşmeleri ve sınırlar: `docs/w6_queue_admin_report.md`.
Testler: `tests/test_admin_server.py` (gerçek HTTP).
