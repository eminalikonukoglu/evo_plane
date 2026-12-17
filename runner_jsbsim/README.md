# runner_jsbsim — A4 JSBSim Koşumcu

Tier-1 hızlı eleme koşumcusu (plan.md §14.1 A4 satırı). İki kademeli huninin
(plan.md §4) ilk katmanı: senaryo havuzu, şampiyon PX4 kontrol yasalarının
yüksek sadakatli Python ikiziyle (A5) birlikte JSBSim'de headless uçurulur;
~1M koşu hızı korunur, hayatta kalanlar ve sınırda kalanlar Tier-2'ye
(A6, gerçek PX4 SITL) aktarılır.

## Rol ve sözleşmeler

- **Üretir:** `flight_result*.parquet` (uçuş telemetrisi;
  `contracts/schemas/flight_result.schema.json`) ve `flight_summary`
  kayıtları (`contracts/schemas/flight_summary.schema.json`; alanlar
  `summarize` ile birebir üretilir, `tier="tier1"`).
- **Tüketir:** `aircraft.xml` (A2), senaryo kayıtları /
  `scenario_pool.parquet` (A3, `contracts/schemas/scenario.schema.json`),
  `autopilot_def.json` (A5 PX4 ikizi kazançları).
- **Sahiplik:** yalnızca `runner_jsbsim/` klasörü (plan.md §14.2). Koşum
  çıktıları `artifacts/gen_NNN/flight_results/tier1/` altında yayınlanır;
  A8'in snapshot alanına yazılmaz (plan.md §14.2, §14.4 kural 5).
- **Görev profili ve başarı tanımı:** plan.md §6 — tam görev (kalkış →
  tırmanış → seyir → yaklaşma → iniş); kaza, G > 3.0, pistten çıkma,
  hedef kaçırma = `failure`; go-around = `partial_success` (plan.md §2
  karar 9).

## Modül yapısı

| Dosya | İçerik |
|---|---|
| `runner.py` | `Tier1Runner` (`workers=5`, `batch_size=512`, `timeout_s=120.0`), `chunked`, `plan_batches`, `summarize`, `worker_entry` |
| `_lazy.py` | `require_jsbsim()` — tembel import; jsbsim yoksa Türkçe `ImportError` |

## Batching ve paralelleştirme planı (Faz 1'de etkinleşir, plan.md §11)

1. `plan_batches` havuzu 5 işçiye (plan.md §2 karar 24: 5 çekirdek → 5
   süreç) dengeli dilimlere böler; bölünmeyen artış son dilimi kısaltır.
2. `Tier1Runner.run` `multiprocessing.Pool(processes=workers)` açar;
   giriş noktası modül seviyesindeki `worker_entry`'dir (pickle
   edilebilirlik şartı).
3. Her işçi dilimini `chunked(dilim, batch_size=512)` ile porsiyonlar;
   her porsiyon ayrı bir havuz görevi olur.
4. Watchdog: porsiyon `apply_async` + `result.get(timeout=timeout_s)`
   ile beklenir; aşan porsiyon düşürülüp `failure` olarak kapatılır —
   gece koşusu kilitlenmez (plan.md §2 karar 25: tam otomatik koşu).
5. Sonuç eşleme: dönen `flight_summary` kayıtları `scenario_id` ile
   havuza eşlenir; telemetri parquet `artifacts/` altına yazılır.

## İskelet durumu

- **Gerçek ve test edilebilir:** `chunked`, `plan_batches`,
  `summarize` (enum/aralık doğrulamalı), `Tier1Runner` alan doğrulaması,
  lazy-import zinciri.
- **Stub:** `Tier1Runner.run` → `NotImplementedError` ("Faz 1'de
  etkinleşir: JSBSim headless toplu koşum"); `worker_entry` yalnızca
  jsbsim ön koşulunu doğrular, placeholder'a elektronik sonuç üretmez
  (yanlış etiket eleme hunisini zehirler).

## jsbsim kurulum notu

`jsbsim` isteğe bağlı bağımlılıktır (`pyproject.toml` `[sim]` extra).
Koşum öncesi:

```bash
pip install -e '.[sim]'
```

Kurulu değilken `require_jsbsim()` Türkçe `ImportError`, `worker_entry`
Türkçe `RuntimeError` fırlatır; buna karşılık paket importu
(`import runner_jsbsim`) ve tüm saf yardımcılar jsbsim'e ihtiyaç duymaz.
