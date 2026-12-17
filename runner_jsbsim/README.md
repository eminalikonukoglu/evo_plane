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
| `runner.py` | `Tier1Runner` (`workers=5`, `batch_size=512`, `timeout_s=120.0`), `chunked`, `plan_batches`, `summarize`, `worker_entry`, `main` (CLI: `--smoke-gen`) |
| `flight.py` | `run_flight` — gerçek tek-uçuş JSBSim koşumu (120 Hz fizik + PX4 ikizi 100 Hz çağrı + Gen-0 taban yedeği), `DEFAULT_AUTOPILOT_DEF`, `DRIVABLE_FCS_CHANNELS` |
| `smoke.py` | `run_smoke` (f16 + reset00 yönetimsiz smoke koşumu), `Tier1CostEstimate`, CLI — Faz 1 hız ölçümü (plan.md §11) |
| `_lazy.py` | `require_jsbsim()` — tembel import; jsbsim yoksa Türkçe `ImportError` |

## Batching ve paralelleştirme (gerçek, plan.md §11)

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
  lazy-import zinciri, `run_flight` gerçek uçuş koşumu,
  `Tier1Runner.run` / `worker_entry` gerçek toplu koşum.
- **Stub:** `PX4Twin.step` (A5, Faz 4) — koşum bunu yakalar, ilk
  `NotImplementedError`'da Gen-0 taban otopilotuna kilitlenir ve
  `twin_stub=True` kaydeder; placeholder'a elektronik sonuç ÜRETİLMEZ.

## Gerçek Koşum (Faz 1, plan.md §6 Tier-1)

`flight.run_flight` tek bir senaryoyu gerçek JSBSim fiziğiyle uçurur:
`f16` + `reset00` (pistten kalkış), kütle senaryonun `mass_kg`'ine göre
yakıt tanklarıyla enjekte edilir (taban 3.000 lb; yakıt=0 → itki=0
örnekleri bozmasın), motor ilk adımda çalıştırılır. Kontrol zinciri:

- **PX4 ikizi** (`PX4Twin.from_definition` → `step`) **100 Hz** karar
  hızında çağrılır; Faz-4 stub olduğu için ilk `NotImplementedError`'da
  Gen-0 taban otopilotuna kilitlenir (`twin_stub=True`).
- **Gen-0 taban otopilotu** kasıtlı olarak vasıfsızdır (plan.md §5):
  faz-bazlı itki programı + alt/hdot tabanlı pitch yasası + merkez-hat PD
  yatış tutuşu + yerde burun-tekeri yön tutuşu. "Orta ama gerçekçi" Gen-0
  sonuç beklenir.
- **Komutlar yalnızca sürülebilir kanallara** yazılır
  (`DRIVABLE_FCS_CHANNELS`, A5 `F16_CHANNEL_MAP`): throttle/elevator/
  aileron/rudder/steer/speedbrake `*-cmd-norm`; TEF/LEF/Hook/Canopy'ye
  dokunulmaz. İniş takımı `gear/gear-cmd-norm`, fren `fcs/brake-cmd`
  harita dışı yardımcı özelliklerdir.
- **Geometri:** düz-hat görev — altı faz kalkış merkezinin uzantısında;
  sapma = enine-iz uzaklık. Rüzgâr ( steady + 7 sn gust + yüksekliğe
  bağlı shear) tüm ufukta birikir: 40 kt yan rüzgâr → pistten çıkma
  beklenir. Kapılar (A3) yalnızca İZLEME amaçlıdır, sonucu etkilemez.
- **Ölçüm:** maksimum G (agl>100 ft), iniş G'si (temas + 0,5 sn pencere),
  dokunma batışı, tailstrike (temas theta > 12°), pist sapması, faz
  süreleri. Sonuç eşleme: kaza → `failure(crash)`; temas yok →
  `partial_success`; iniş G > 3.0 → `hard_landing`; temas sonrası sapma
  > 200 m → `runway_exit`.

### CLI

```bash
python -m runner_jsbsim.runner --smoke-gen            # 3 senaryo (seed=42)
python -m runner_jsbsim.runner --smoke-gen --count 5 --seed 7
python -m runner_jsbsim.runner --smoke-gen --workers 3
python -m runner_jsbsim.runner --smoke-gen --telemetry --out-dir artifacts/smoke_gen
```

Çıktılar `--out-dir` altına yazılır: her senaryo için
`flight_summary_<id>.json` (Draft 2020-12 şema doğrulaması geçer) ve
`--telemetry` ile `telemetry/<id>.csv` (100 Hz) + `<id>.flight_result.json`
(`flight_result` şeması geçer). Konsola Türkçe özet satırları ve toplam
duvar süresi yazılır.

### Referans koşum (seed=42, 3 senaryo, 2026-12-17)

| Senaryo | Rüzgâr | Kütle | Arıza | Sonuç | max G | Sapma | Batış |
|---|---|---|---|---|---|---|---|
| `m42-000000` | 0 kt | 6.400 kg | yok | `failure` (hard_landing) | 2,47 | 2,1 m | 2,44 m/s |
| `m42-000001` | 1,5 kt | 7.551 kg | cg_shift | `full_success` | 2,50 | 4,2 m | 0,42 m/s |
| `m42-000002` | 24 kt | 10.513 kg | sensor_noise | `failure` (hard_landing) | 2,77 | 17,3 m | 3,97 m/s |

Uçuş başına ~7-10 sn duvar süresi (120 Hz, 91.200 adım); 3 senaryo sıralı
~24 sn, 3 işçiyle ~15 sn. Gen-0 beklentisiyle uyumlu seyir: sakin hava
inişi tamamlanır (bir senaryo `full_success`), vasıflı taban otopilotun
flare hattı iki senaryoda `hard_landing` (G > 3.0) verir — kaza yoktur,
kapı ihlalleri (ör. ALCALMA 3000 fpm) izlemede raporlanır.

## Smoke Test & Tier-1 Maliyet Sabiti

Faz 1'in ilk ölçüm görevi (plan.md §11; docs/jet_model_scan.md §5 madde 1):
`f16` + `reset00` (pistten-kalkış IC'leri) ile tek yönetimsiz koşu — otopilot
yoktur, amaç JSBSim entegrasyonunu doğrulamak ve fizik adımının duvar-saati
maliyetini ölçmektir (plan.md §10: tahminler gerçek ölçümle kalibre edilir).

```bash
python -m runner_jsbsim.smoke --seconds 10 --estimate --report-dir artifacts/smoke
```

**Çıktı alanları (`run_smoke` dönüşü / JSON raporu):**

| Alan | Anlamı |
|---|---|
| `model`, `ic`, `dt_s` | Yüklenen model/IC ve adım aralığı |
| `sim_time`, `steps` | Ulaşılan sim saniyesi ve atılan fizik adımı |
| `wall_time_s`, `per_step_ms` | Koşum duvar süresi ve adım başına milisaniye (Tier-1 maliyet sabiti) |
| `model_load_s` | `f16` model yükleme süresi |
| `altitude_ft` / `speed_fps` | Son durum: irtifa (ASL) / toplam hız (Vt) |
| `engine_on`, `solver_ok` | Motor çalışma durumu (IC'den) / çözücünün koşuyu bitirmeden durup durmadığı |

**Maliyet denklemi (`Tier1CostEstimate`):**

```
per_flight_mission_s = (duvar_sn / sim_sn) × 480 sn   # 480 = 60 × mission_multiplier
generation_hours     = per_flight_mission_s × scenarios_per_gen / workers / 3600
```

- `mission_multiplier=8.0`: standart 60 sn smoke ↔ ~8 dk tam görev (480/60;
  profil plan.md §6: kalkış → tırmanış → seyir → yaklaşma → iniş). Görev
  uzunluğu smoke uzunluğundan bağımsızdır: `mission_sim_seconds = 480 sn`.
- Varsayılan: 1.000.000 senaryo / 5 işçi süreç (plan.md §2 karar 24).
- Sonuç **fizik alt sınırıdır**: PX4 ikizi kontrol maliyeti ve telemetri
  yazımı dahil değildir; plan.md §10 hedefi (8–14 saat/nesil) ile karşılaştırın.
- Zamanlamadan önce ayrı bir geçici örnek üzerinde 120 adımlık ısınma
  koşusu atılır; ardından 3 taze örnek koşulur ve en düşük duvar süreli
  tur raporlanır (OS jitter'i `per_step_ms`'i şişirmez, sim saati her
  turda tam 0'dan başlar). Rapor alanı: `measure_runs`.
- Rapor JSON'u `--report-dir` verilirse `artifacts/smoke/smoke_f16_<ts>.json`
  altına yazılır (`artifacts/` koşum çıktısı köküdür, plan.md §14.2).

## jsbsim kurulum notu

`jsbsim` isteğe bağlı bağımlılıktır (`pyproject.toml` `[sim]` extra).
Koşum öncesi:

```bash
pip install -e '.[sim]'
```

Doğrulanmış sürüm: **jsbsim 1.3.3** — `cp314-cp314-win_amd64` tekerleği
Python 3.14 `.venv`'sine sorunsuz kuruldu (2026-12-17); bağlamlar
snake_case'tir (`load_model`, `load_ic(ad, True)`, `run_ic`, `run`).

Kurulu değilken `require_jsbsim()` Türkçe `ImportError`, `worker_entry`
Türkçe `RuntimeError` fırlatır; buna karşılık paket importu
(`import runner_jsbsim`) ve tüm saf yardımcılar jsbsim'e ihtiyaç duymaz.
