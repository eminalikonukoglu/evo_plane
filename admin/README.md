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

## Dosyalar

| Dosya | İçerik |
|-------|--------|
| `server.py` | `AdminApp` (HTTP'den bağımsız yönlendirme + uçlar), `_AdminHandler` (`BaseHTTPRequestHandler`), `create_server(...)`, `default_def_bundle()`, `main()`. `ThreadingHTTPServer`, gövde sınırı 32 MB, `safe_name` ile telemetri yolu kısıtı. |
| `assets.py` | `ADMIN_HTML`: tek sayfa HTML + gömülü CSS/JS (vanilla, harici bağımlılık yok; `__TOKEN__` yer tutucusu sunucuda doldurulur). |

## Sekmeler

1. **Panel** — sayaç kartları (toplam, bekleyen, koşan, biten, hatalı/iptal,
   tam başarı, ort. max G, son 60 sn hız), engine tablosu (kalp atışı / canlı),
   partiler (ilerleme çubuğu, tam başarı, Değerlendir / CSV).
2. **Senaryo Listesi** — eksen formu (hız, yön, kütle kesri, CG, arıza türleri,
   şiddet, başlangıç fazı), mod (tam çarpım / ağırlıklı örneklem), tohum,
   hazır seçimler; canlı kombinasyon + süre tahmini (≈0,44 uçuş/sn, 5 işçi);
   CSV indir; üret + kuyruğa ekle (ya da `enqueue=false` ile hazır parti);
   CSV yükle (satır hataları raporu).
3. **Değerlendirme** — `metrics.evaluate` kartları, RCA etiketleri, başarısızlık
   sebepleri, outcome dağılımı, filtrelenebilir tablo; satıra tıkla → iş detayı
   (senaryo alanları, `flight_summary` JSON'u, telemetri grafiği: İrtifa / AGL /
   Hız / Yük faktörü nz). Parti aksiyonları: CSV, yeniden dene, bekleyenleri
   iptal et, sil.
4. **Kuyruk** — iş listesi (filtre/arama), satır başına retry/cancel/detay,
   toplu "hatalı/iptalleri yeniden dene".

Hash yönlendirme: `#tab=eval&batch=<id>&job=<id>` doğrudan açılır.

## API (özet)

`GET /`, `/api/health`, `/api/defaults`, `/api/state`, `/api/jobs`,
`/api/jobs/<id>`, `/api/jobs/<id>/telemetry`, `/api/batches`,
`/api/batches/<id>/csv`, `/api/batches/<id>/evaluation`;
`POST /api/batches/estimate`, `/api/csv/export`, `/api/batches/generate`,
`/api/batches/import`, `/api/batches/<id>/{retry-failed,cancel,delete}`,
`/api/jobs/<id>/{retry,cancel}`, `/api/queue/retry-failed`.
Tam tablo, CSV/kuyruk sözleşmeleri ve sınırlar: `docs/w6_queue_admin_report.md`.
Testler: `tests/test_admin_server.py` (9 test, gerçek HTTP).
