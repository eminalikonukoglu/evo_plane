# contracts/ — Donmuş Sözleşmeler (A10 QA & Entegrasyon)

Bu dizin, 10-agent mimarisindeki modüller arası **veri sözleşmelerini** taşır
(plan.md §14.3). Sözleşmeler Faz 0'da A10 tarafından yazılır ve sürümü
kilitlenir; değişiklik ancak aşağıdaki sürüm kuralı ile yapılabilir.

Tüm şemalar **JSON Schema draft 2020-12** kullanır (`$schema` alanı zorunludur)
ve `contracts/examples/` altında aynı kök adla doğrulanmış örneklerle eşleşir.
Güncel sürümler ve kabul edilen en eski sürümler `contracts/versions.json`
içindedir. Doğrulama: `python -m pytest tests -q` (bkz. `tests/test_contracts.py`;
sürüm/geriye-uyum makine denetimi `tests/test_contract_compat.py`;
`aircraft_def` 1.1.0 için `tests/test_schema_aircraft_v110.py`;
`aircraft_def` 1.2.0 (genom v2) için `tests/test_schema_aircraft_v120.py`;
`autopilot_def` 1.1.0 için `tests/test_schema_autopilot_v110.py` ve 1.2.0
(`loop_structure`) için `tests/test_w12_2_loop_structure.py`;
`scenario` için `tests/test_schema_v110.py`, `tests/test_schema_scenario_v120.py` ve
`tests/test_schema_scenario_v130.py`; `flight_summary` için `tests/test_schema_v120.py` ve
`tests/test_schema_flight_summary_v130.py` — 1.4.0 `fuel_route_kg` dahil).

## Sözleşme Listesi

| # | Sözleşme (kök ad) | Şema | Örnek | Üretici Agent | Tüketici Agent |
|---|-------------------|------|-------|---------------|----------------|
| 1 | `aircraft_def` | `schemas/aircraft_def.schema.json` | `examples/aircraft_def.example.json` | **A2** (Gövde / AeroSandbox) | A4 (JSBSim Koşumcu), A6 (PX4 SITL) |
| 2 | `scenario` | `schemas/scenario.schema.json` | `examples/scenario.example.json` | **A3** (Senaryo Üretici) | A4 (JSBSim Koşumcu), A6 (PX4 SITL) |
| 3 | `autopilot_def` | `schemas/autopilot_def.schema.json` | `examples/autopilot_def.example.json` | **A5** (PX4 İkizi) | A4 (JSBSim Koşumcu), A6 (PX4 SITL) |
| 4 | `flight_result` | `schemas/flight_result.schema.json` | `examples/flight_result.example.json` | **A4 / A6** (Koşumcular) | A7 (Metrik & Kök Neden) |
| 5 | `flight_summary` | `schemas/flight_summary.schema.json` | `examples/flight_summary.example.json` | **A4 / A6** (Koşumcular) | A7 (Metrik & Kök Neden) |
| 6 | `metrics` | `schemas/metrics.schema.json` | `examples/metrics.example.json` | **A7** (Metrik & Kök Neden) | A1 (Orkestratör), A2 (Gövde), A5 (PX4 İkizi), A8 (Snapshot) |
| 7 | `snapshot_manifest` | `schemas/snapshot_manifest.schema.json` | `examples/snapshot_manifest.example.json` | **A8** (Snapshot & Veri) | A9 (Timelapse Oynatıcı) |
| 8 | `batch_row` | `schemas/batch_row.schema.json` | `examples/batch_row.example.json` | **A3** (Senaryo Üretici) | A1 (Orkestratör/kuyruk), A10 (test) |
| 9 | `queue_job` | `schemas/queue_job.schema.json` | `examples/queue_job.example.json` | **A1** (Orkestratör — kuyruk) | A9 (panel), A10 (test) |

**W6.3 notu:** plan.md §14.3'teki 7 çekirdek sözleşmeye ek olarak W6.3'te iki
yardımcı biçim (`batch_row`: `scenarios/batch.py` CSV satırı; `queue_job`:
`QueueStore.list_jobs`/`get_job` kuyruk işi görünümü) dondu. İkisi de
**geriye uyumlu yeni kök** biçimdir (1.0.0); mevcut 7 çekirdek sözleşmenin
içeriği ve sürümü değişmedi.

Notlar:

- **A1 (Orkestratör)** tüm sözleşmeleri salt-okur tüketir (plan.md §14.1).
- Go-around = `partial_success`: `flight_summary` içindeki `outcome` alanında
  go-around yapan uçuş **tam başarı sayılmaz** (plan.md §2 karar #9).
- `metrics.rca` etiketleri: fiziksel kök nedenler A2'ye (AeroSandbox),
  kontrol kaynaklı kök nedenler A5/A6'ya (PX4 tarafı) yönlendirilir.
- Dosya sahipliği tek yazar kuralına tabidir: `contracts/OWNERSHIP.toml`
  (lint: `tests/test_ownership.py`).

## Sürüm Kuralı (Değişiklik = Sürüm Artışı + A1 Onayı)

1. **Her şemada `x-version` alanı bulunur.** Başlangıç sürümü: `1.0.0`.
2. **Herhangi bir değişiklik sürüm artışı gerektirir** — alan ekleme, alan
   düzenleme (enum/aralık daraltma dahil), zorunlu alan değişikliği veya alan
   kaldırma. Semantik sürümleme uygulanır:
   - `1.x.y` → `1.x+1.y`: geriye dönük uyumlu ekleme (opsiyonel alan, gevşeme),
   - `x.y.z` → `x+1.0.0`: **kıran** değişiklik (alan kaldırma, enum/anlam
     değişimi, zorunlulaştırma).
3. **A1 onayı zorunludur:** sözleşme PR'ı, tüketen agent'ların etkisini
   göstermeden merge edilemez (merge kapısı: A10 gate testleri, plan.md §14.4).
4. **Back-compat penceresi:** tüketen agent'lar eski sürümü **bir sürüm
   boyunca** desteklemekle yükümlüdür; bu pencere kapanmadan kıran değişikliğin
   tüketici tarafı güncellenmelidir.
5. Bu dizindeki **her değişiklik A10 tarafından yapılır**; diğer agent'lar
   yalnızca okur.
6. **Sürüm artışı `contracts/versions.json` ile birlikte yapılır:** her kök
   şema için `{"current": "x.y.z", "min_accepted": "x.y.z"}` kaydı güncellenir
   (`current` = şemanın `x-version` değeri; `min_accepted` = tüketicilerin hâlâ
   kabul ettiği en eski sürüm, back-compat penceresi). `test_contract_compat.py`
   `x-version` ↔ `versions.json` uyumunu, SemVer biçimini, donmuş v1.0.0
   `required` kümelerine karşı `required` listesinin büyümediğini ve donmuş
   örneklerin güncel şemalarda geçerliliğini denetler. **Sürüm artışı olmadan
   `required` büyütmek test kapısında reddedilir.**

## Donmuş Örnek Kuralı

- `contracts/examples/*.example.json` **DONMUŞTUR**: yeni alan eklendiğinde
  (minor sürüm) bile değiştirilmez; eski örnek yeni şemada da geçerli olmak
  zorundadır (geriye-uyum kanıtı). Bu dizinde yalnız 9 donmuş kök örnek
  bulunur (7 çekirdek + `batch_row` + `queue_job`).
- Yeni sürümlerin yeni alanlarını gösteren örnekler `tests/data/` altında
  yaşar (ör. `tests/data/aircraft_def_v110_sample.json`,
  `tests/data/autopilot_def_v110_sample.json`); `contracts/examples/` altına
  yeni örnek eklenmez (`test_contracts.py` şema-örnek çiftlerini,
  `test_contract_compat.py` örnek kök kümesini sabit 9 tutar).
- `airframe/definition.py` gibi üretici veri modelleri yeni blokları ve
  tanınmayan kök anahtarları (`extra`) kayıpsız taşır; `to_dict` çıktısı
  yeni alanlar `None` iken v1.0.0 örneğiyle bayt-bayt aynı kalır.

## Sürüm Geçmişi

### `flight_summary` 1.3.0 → 1.4.0 (geriye-uyumlu; 2026-12-28, W12.5)

W12.5 (sabit rota yakıtı ve koşu sağlamlığı) dalgasında `flight_summary` şeması
**minor** sürüm artışıyla 1.4.0'a yükseltildi (`contracts/versions.json`:
`{"current": "1.4.0", "min_accepted": "1.0.0"}`). Değişiklik **additive ve
opsiyoneldir**; `required` listesi, mevcut alanlar ve `contracts/examples/*`
altındaki donmuş v1.0.0 örnekleri değişmedi (donmuş örneklere dokunulmadı).

**`flight_summary` 1.4.0 — yeni opsiyonel alan (W12.5 w12-v2 ölçütü):**

| Alan | Tip / sınır | Anlam (üretici: `runner_jsbsim/flight.py::run_flight`, `runner.py::summarize`) |
|---|---|---|
| `fuel_route_kg` | number ≥ 0 \| null | Sabit rota yakıtı (kg): temas noktası **80 nm**'de olsaydı yanacak yakıt; mesafe farkı uçağın seyir sonundaki kg/nm tüketimiyle kapatılır. Temas ya da seyir ölçümü yoksa `null`. |

- `fuel_route_kg` `required` listesine eklenmedi; alan yokken (v1.0.0–v1.3.0)
  özetler değişmeden geçerlidir.
- `runner.py::summarize(..., fuel_route_kg=...)` kw-only alanı doğrular
  (negatif/NaN/Inf/bool → Türkçe `ValueError`); ölçüm yoksa `null` yazılır.
- Tüketici: `orchestrator/selection_w12.py::row_fuel_per_nm` (w12-v2'de
  `fuel_route_kg/80` öncelikli; alan yoksa eski `fuel_per_nm_kg`'ye düşer;
  `score_version` `w12-v1` → `w12-v2`) ve `scripts/w12_acceptance.py`
  (`summarize_config` / `evaluate_acceptance`; `fuel_per_nm_kg_median` artık
  sabit-rota değerinden hesaplanır). Eski `w12-v1` koşuları `--resume` ile
  sürdürülemez; kabul aracı `score_version="w12-v1"` köklerini reddeder
  (`AcceptanceError`, CLI çıkış 2).
- Kanıt testleri: `tests/test_schema_flight_summary_v130.py` (1.4.0 şema şekli,
  geçerli/geçersiz değerler, `summarize` doğrulaması),
  `tests/test_contract_compat.py` (`flight_summary` 1.4.0 `required`
  büyümemesi, donmuş örneklerin geçerliliği), `tests/test_w12_d2_summary_fields.py`,
  `tests/test_w12_5_infra.py`, `tests/test_w12_d4_acceptance.py`.
- `contracts/examples/flight_summary.example.json` **DONMUZ dokunulmadı**
  (v1.0.0-era örnek 1.4.0'da da geçerlidir).

### `autopilot_def` 1.1.0 → 1.2.0 (geriye-uyumlu; 2026-12-24, W12.2)

W12.2 iniş odaklı düzeltme turunda A2'nin çevrim yapısı sentezi için
`autopilot_def` şeması **minor** sürüm artışıyla 1.2.0'a yükseltildi
(`contracts/versions.json`: `{"current": "1.2.0", "min_accepted": "1.0.0"}`).
Değişiklik **additive ve opsiyoneldir**; `required` listesi, `family`/`source`
enum'ları, mevcut alanlar ve donmuş `contracts/examples/*` örnekleri
değişmedi:

- **Yeni opsiyonel üst düzey `loop_structure` nesnesi** (`additionalProperties:
  false`; kök `required` içinde değil): `pitch_vertical` (`direct` |
  `cascade_vs`, varsayılan `direct`), `pitch_rate` (`p` | `pi`, varsayılan
  `p`), `flare` (`sink_pi` | `sink_pi_hddot`, varsayılan `sink_pi`), `speed`
  (`pi` | `pi_accel`, varsayılan `pi`), `low_alt_guard` (boolean, varsayılan
  `false`). Blok yokken eski davranış bayt-eşittir; bilinmeyen/geçersiz
  değerler controller `_parse_loop_structure` tarafından sessizce varsayılana
  düşürülür (opsiyonel alan disiplini — koşum hatası üretmez).
- **Çevrim kazanımları** (`fw_vs_alt_kp`, `fw_vs_kp`, `fw_vs_ki`,
  `fw_vs_hdot_max_fps`, `fw_vs_low_agl_fps`, `fw_vs_blend_agl_ft`,
  `fw_pitch_rate_ki`, `fw_flare_hddot_kp`, `fw_throttle_accel_ff`,
  `fw_sink_guard_kp`, `fw_sink_guard_agl_ft`, `fw_sink_guard_sink_fps` — 12
  adet) `gains` serbest sözlüğünde taşınır; `energy_guidance` yeni
  `low_speed_thr_kp` / `low_speed_thr_margin_kt` anahtarları da serbest
  sözlükte olduğundan ek şema değişikliği gerektirmedi.
- **Kanıt/geriye uyum:** `tests/test_w12_2_loop_structure.py` (şema 1.2.0,
  donmuş v1.0.0 örneği + v1.1.0 örneği 1.2.0'da geçerli, `loop_structure`
  tam/kısmi/boş geçerli, bilinmeyen alan/enum dışı/yanlış tip reddedilir,
  PX4Twin kayıpsız tur), `tests/test_contract_compat.py::test_autopilot_def_v120_is_additive_and_optional`,
  `tests/test_schema_autopilot_v110.py` (x-version pin güncellendi; v1.1.0
  alanları/örnekleri geçerli), `tests/test_w12_d2_controller.py` yeni
  `_parse_loop_structure`/`step`/`roundtrip` testleri ve
  `tests/test_w12_d2_synthesis.py` (çıktı `loop_structure` şema hatası yok).
- `contracts/examples/autopilot_def.example.json` **DONMUZ dokunulmadı**;
  yeni sürüm örneği `tests/data/` altına eklenmedi (şema testleri örnek AP'leri
  doğrudan içeride üretir).

### W12.1 (2026-12-24) — `speed_track_rms_kt` tanım netleştirmesi (sürüm DEĞİŞMEDİ: 1.3.0)

W12.1 düzeltme dalgasında `flight_summary` şemasının **sürümü ve `required`
listesi değişmedi** (`x-version` 1.3.0, `versions.json` aynı); yalnız
`speed_track_rms_kt` alanının `description` metni gerçek ölçüme göre
güncellendi:

- Ölçülen hız **TAS** (`vt`; `vt_fps / KT2FPS`) — eski tanımdaki `vc` (CAS)
  seyirde CAS/TAS ≈ 0,74 farkından ~80 kt sabit hata veriyordu; otopilot faz
  hız hedeflerini TAS olarak uygular.
- Hedef, faz hedeflerinin basamağı değil **sürekli faz rampasıdır**:
  `hedef_k(t) = spd[k−1] + (spd[k] − spd[k−1]) · clamp((t − phase_start[k]) / süre_k, 0, 1)`
  (k = 1..5; rampa başlangıcı önceki fazın hedefi; kalkışta gerçek kalkış hızı
  180 kt).

Alan tipi/sınırı (`number ≥ 0 | null`), diğer tüm alanlar ve `alt_track_rms_ft`
(irtifa sabit hedefi) değişmedi. Üretici: `runner_jsbsim/flight.py::run_flight`
(`ramp_spd_kt`, `s2["vt"]`); tüketici: `orchestrator/selection_w12.py`
(`hiz_takibi_yetersiz`: göreli +%10 + koşullu 25 kt tavanı — W12.1 ölçümlerinde
25 kt mutlak tavanını karşılayan aday hâlâ yok). Kanıt:
`tests/test_w10_flight.py`
(`test_real_flight_wow_touchdown_grace_rollout_and_tas_speed_track`),
`tests/test_w12_d2_summary_fields.py`, `tests/test_schema_flight_summary_v130.py`.

### `flight_summary` ve `scenario` 1.2.0 → 1.3.0 (geriye-uyumlu; 2026-12-23, W12 D2)

W12 D2 (yapı taşları) dalgasında A5 tarafından yapılan iki **minor** sürüm
artışı. Her iki şemada da değişiklikler **additive** ve **opsiyoneldir**;
kök/alt blok `required` listeleri, mevcut alan/enum anlamları ve
`contracts/examples/*` altındaki donmuş v1.0.0 örnekleri değişmedi.
`contracts/versions.json` içinde `flight_summary` ve `scenario` →
`{"current": "1.3.0", "min_accepted": "1.0.0"}` olarak güncellendi (diğer
kökler değişmedi).

**`flight_summary` 1.3.0 — yeni opsiyonel özet alanları (W12 D2 A1 üretimi; A4 D3 tüketimi):**

Plan §4 ortak alan listesi + A1'in ek `landing_distance_m` alanı (A4 Pareto
üçüncü ölçütü "iniş mesafesi"). Sekizi de `required` listesine eklenmedi;
alan yokken eski (v1.0.0–v1.2.0) özetler değişmeden geçerlidir. Tipler
`["number", "null"]` (ölçüm yoksa `null`; `sink_rate_ms` mevcut hâliyle
`number` kaldı):

| Alan | Tip / sınır | Anlam (üretici: `runner_jsbsim/flight.py`, `runner.py::summarize`) |
|---|---|---|
| `fuel_used_kg` | number ≥ 0 \| null | görev boyunca tüketilen yakıt (kg; başlangıç−bitiş) |
| `distance_nm` | number ≥ 0 \| null | görev yer mesafesi (deniz mili; lat/lon adım toplamı) |
| `fuel_per_nm_kg` | number ≥ 0 \| null | mil başına yakıt = `fuel_used_kg / distance_nm` (mesafe ≤ 0 ya da veri yoksa null) |
| `td_speed_error_kt` | number \| null (işaretli, sınır yok) | `touchdown.vc_kt − 150` kt; temas yoksa null |
| `speed_track_rms_kt` | number ≥ 0 \| null | hava fazları (1–5) hız takip RMS'i (kt; `vc − plan hız hedefi`) |
| `alt_track_rms_ft` | number ≥ 0 \| null | hava fazları (1–5) irtifa takip RMS'i (ft; `alt − plan irtifa hedefi`) |
| `control_saturation_frac` | number 0–1 \| null | kontrol adımlarının doygun kanal (elevator/aileron/rudder \|komut\| ≥ 0.98 ya da gaz ≤ 0.02 / ≥ 0.98) oranı |
| `landing_distance_m` | number ≥ 0 \| null | temas noktasından rollout sonuna kadar yatay yer mesafesi (m; görev penceresi içinde; temas yoksa null) |

Ayrıca `sink_rate_ms` (1.0.0'dan beri mevcut) anlamı korunur: temas anı
batışı (m/s); temas yoksa 0.0. `runner.py::summarize` yeni alanları kw-only
kabul eder, doğrular (negatif/sınır dışı/NaN → Türkçe `ValueError`),
`fuel_per_nm_kg` ve `td_speed_error_kt`'yi uygun girdilerden türetir;
`_dropped_summary` (altyapı hatası) yolu yeni alanlarda `null` / 0.0 ile
geçerlidir.

**`scenario` 1.3.0 — yeni opsiyonel `wind.turbulence` bloğu (W12 D2 A1):**

`wind` altında kapalı (`additionalProperties: false`) opsiyonel nesne:

- `model`: `string`, enum `["dryden"]`, varsayılan `"dryden"` (desteklenen tek
  model; MIL-F-8785C / MIL-HDBK-1797 Dryden biçimi).
- `intensity`: `number`, `minimum: 0`, **zorunlu** — dikey rüzgâr
  bileşeninin standart sapması σ_w (kt); 0 = türbülans yok.
- `seed`: `integer`, `minimum: 0`, opsiyonel — RNG tohumu; verilmezse
  senaryonun kök `seed` alanı kullanılır.

Blok yoksa eski sinüs rüzgâr/gust/shear modeli bayt-eşit kalır (v1.0.0–v1.2.0
üretimleri bu şema altında geçerli). Tüketici
`runner_jsbsim/turbulence.py::turbulence_from_scenario` bloğu doğrular
(geçersiz değer Türkçe `ValueError`) ve `DrydenTurbulence` üreteci kurar.
Üretici (`scenarios/` A3) bloğu bu dalgada varsayılan olarak yazmaz (opt-in).

Kanıt testleri: `tests/test_schema_flight_summary_v130.py` (yeni alanların
şema şekli, geçerli/geçersiz değerler, türetme senaryoları, v1.0.0 örneği +
gerçek örnekler + `summarize` çıktısı), `tests/test_schema_scenario_v130.py`
(turbulence geçerli/geçersiz, kapalı blok, varsayılanlar, v1.0.0/v1.1.0/v1.2.0
ve `gen_mission_scenarios` uyumu), `tests/test_contract_compat.py`
(`test_flight_summary_v130_is_additive_and_optional`,
`test_scenario_v130_is_additive_and_optional`, `required` büyümemesi,
`x-version` ↔ `versions.json`), `tests/test_w12_d2_summary_fields.py`,
`tests/test_w12_d2_dryden.py`.

### `scenario` 1.1.0 → 1.2.0 (geriye-uyumlu; 2026-12-23, W12 D1)

W12 D1 onarım dalgasında (S1 — iki motorlu uçuş) yapılan **minor** sürüm
artışı. Tek değişiklik **additive** ve **opsiyoneldir**; `required` listeleri
(kök ve `failure` bloğu), mevcut alan/enum anlamları ve
`contracts/examples/*` altındaki donmuş v1.0.0 örnekleri değişmedi.
`contracts/versions.json` içinde `scenario` →
`{"current": "1.2.0", "min_accepted": "1.0.0"}` olarak güncellendi (diğer
kökler değişmedi).

**Yeni opsiyonel alan — `failure.engine_scope`:**

- `type: string`, `enum: ["single", "all"]`, `default: "single"`.
- `"single"` (varsayılan): motor arızasında **tek motor kaybı** — çok motorlu
  uçakta (`engine.count > 1`) yalnız `engine[0]` spool-down ile kalıntıya
  söner, diğer motor(lar) komut edilen gazda kalır; tek motorlu uçakta
  (`count = 1`) toplam kayıpla birebir aynıdır.
- `"all"`: eski **toplam itki kaybı** davranışı — tüm motorlar söner.
- Alan yoksa tüketici `"single"` kabul eder (v1.0.0/v1.1.0 üretimleri
  değişmeden geçerlidir). Yalnız `failure.type = "engine"` için anlamlıdır.
- Üretici (`scenarios/` A3) alanı varsayılan olarak yazmaz; tüketici
  (`runner_jsbsim/flight.py::_engine_failure_scope`) opsiyonel okur ve
  geçersiz değeri Türkçe `ValueError` ile reddeder. `Failure` veri modeli
  (`scenarios/models.py`) bu dalgada değiştirilmedi.
- Kanıt testleri: `tests/test_schema_scenario_v120.py` (şema şekli, geçerli/
  geçersiz değerler, v1.0.0 örneği + 3 gerçek v1.0.0 kaydı + v1.1.0 tabanı +
  `gen_mission_scenarios` çıktısı), `tests/test_contract_compat.py`
  (`test_scenario_v120_is_additive_and_optional`, `required` büyümemesi,
  `x-version` ↔ `versions.json`), `tests/test_w12_d1_multimotor.py`
  (`_engine_failure_scope` / `engine_scope` stub davranışı).

### `aircraft_def` 1.1.0 → 1.2.0 (geriye-uyumlu; 2026-12-23, W11)

W11 sözleşme dalgasında (genom v2) yapılan **minor** sürüm artışı.
Değişikliklerin tamamı **additive**tir: kök ve mevcut alt blokların `required`
listeleri, mevcut alan/enum anlamları ve `contracts/examples/*` altındaki
donmuş v1.0.0 örnekleri değişmedi; v1.0.0 ve v1.1.0 biçimindeki belgeler
1.2.0 şeması altında geçerlidir. `contracts/versions.json` içinde
`aircraft_def` → `{"current": "1.2.0", "min_accepted": "1.0.0"}` olarak
güncellendi (diğer kökler değişmedi). Yeni v2 alanlarını gösteren örnek
`contracts/examples/` altına eklenmedi (donmuş örnek kuralı; küme sabit 9);
uçan kanat tam v2 örneği `tests/data/aircraft_def_v120_sample.json` altındadır.
`contracts/examples/*` ve `tests/data/aircraft_def_v110_sample.json`
**donmuştur, değiştirilmedi**.

**Yeni opsiyonel kök bloklar** (hepsi `additionalProperties: false`, blok
yoksa eski davranış; `required` kök listesine eklenmedi):

1. **`topology`** — zorunlu `layout`: enum `conventional`, `flying_wing`,
   `canard`, `tandem`, `v_tail`, `bwb`, `boxwing`, `lifting_body`. Blok
   açıksa `layout` zorunludur; blok yoksa tanım eski (legacy) yoldadır.
2. **`control_surfaces`** — dizi; her öğe kapalı nesne, zorunlu `name` (boş
   olamaz), `kind` (enum `elevator`, `aileron`, `rudder`, `elevon`,
   `ruddervator`, `canard`, `flaperon`, `speedbrake`, `flap`, `tvc`),
   `surface` (enum `wing`, `htail`, `vtail`, `canard`, `engine`). Opsiyonel
   alanlar ve şema varsayılanları: `side` (`both|left|right|center`,
   varsayılan `both`), `span_frac` (2 sayı, her biri 0–1, varsayılan
   `[0.55, 1.0]`), `chord_frac` (2 sayı, her biri 0–1, varsayılan
   `[0.70, 1.0]`), `deflection_max_deg` (1–45, varsayılan 20), `mix` (kapalı
   nesne; yalnız `elevator`/`aileron`/`rudder`, her biri −2…2). Aralık
   dizilerinde sıra şemada zorlanmaz (yalnız öğe aralığı denetlenir; tüketici
   `[başlangıç, bitiş]` bekler).
3. **`morphing`** — tüm alanlar opsiyonel: `enabled` bool, `axis` (enum
   `twist`, `camber`, `sweep`, `span`, `dihedral`), `range_deg` 0–45, `mode`
   (enum `static`, `quasi_static`). W11'de yalnız genom alanıdır; uçuşta
   dinamik şekil değişimi W12 kapsamındadır.
4. **`mass_balance`** — tüm alanlar opsiyonel: `cg_fraction` 0–1,
   `ixx_slug_ft2`/`iyy_slug_ft2`/`izz_slug_ft2` > 0, `ixz_slug_ft2` işaretli
   sayı, `items[]` (kapalı; zorunlu `name` boş olamaz, `mass_kg` ≥ 0, `x_m`,
   `y_m`, `z_m` sayı), `wing_kg_m2` > 0, `fixed_systems_kg` ≥ 0.

**Genişletilen v1.1.0 blokları:**

5. **`planform`** — `stations[].airfoil` artık `oneOf` ile ad dizgesi **ya da**
   kapalı nesne: `{"kind": "naca4", "m": 0–0.09, "p": 0.2–0.6,
   "t": 0.05–0.2}` (dördü de zorunlu; sadece bu dört anahtar) ya da
   `{"kind": "kulfan", "upper": [8 sayı], "lower": [8 sayı],
   "trailing_edge_thickness"?: 0–0.03, "name"?: dizge}` (`upper`/`lower`
   zorunlu, tam 8'er sayı; yalnız bu anahtarlar). Yeni opsiyonel `winglet`:
   kapalı nesne, tüm alanlar opsiyonel — `height_m` 0–3, `cant_deg` 0–90,
   `toe_deg` −15…15, `sweep_deg` −10…60.
6. **`tails`** — mevcut alanlara ek opsiyonel: `arm_m` ≥ 0, `sweep_deg`,
   `dihedral_deg`, `taper` 0.1–1.0, `thickness_ratio` 0.03–0.18,
   `fin_cant_deg` 0–45. Blok kapalı kalır (`additionalProperties: false`).
7. **`fuselage`** — yeni opsiyonel `sections` dizisi (minItems 2, maxItems 16);
   her kesit kapalı nesne, zorunlu `x_frac` 0–1 (burundan kuyruğa), `width_m`
   > 0, `height_m` > 0; opsiyonel `z_offset_m` sayı. Mevcut zarf alanları
   (`length_m`, `max_width_m`, `max_height_m`) değişmedi.
8. **`propulsion`** — `units[]` öğelerine opsiyonel `vector_deg` ([pitch_deg,
   yaw_deg], tam 2 sayı) ve `name` (boş olamaz dizge) eklendi; öğe kapalı
   kalır (mevcut `position_m`/`thrust_n`/`type`/`count` değişmedi).

**Koordinat kuralı (genom v2, tüketici modüller için):** gövde ekseni x ileri,
y sağa, z yukarı; `planform.stations[].le_x_m` kök hücum kenarına göre
(x=0 kök LE; süpürme → uçta negatif `le_x_m`), `y_frac` 0 kök → 1 uç,
`z_m` yukarı pozitif; `fuselage.sections[].x_frac` burundan kuyruğa 0→1;
`tails.arm_m` CG'den kuyruk AÇ'ına pozitif mesafe (kuyruk arkada).
AeroSandbox x-ekseni geriye pozitiftir (`asb_x = −x_ileri`); dönüşüm ilgili
modülde tek yerde yapılır.

**`airframe/definition.py` — kayıpsız tur:** `AircraftDefinition` alanlarına
`topology` (dict|None), `control_surfaces` (list|None), `morphing` (dict|None),
`mass_balance` (dict|None) eklendi; `_OPTIONAL_BLOCKS` ve `_KNOWN_ROOT_KEYS`
genişledi. `None` olan bloklar `to_dict` çıktısına yazılmaz (hiçbiri yokken
çıktı v1.0.0 örneğiyle bayt-eşit; `example()` değişmedi). `from_dict` yeni
blokları derin kopyayla tipli alanlara taşır, `to_dict` geri yazar
(`from_dict(d.to_dict()) == d`), yeni bloklar `extra` ile çakışmaz (bilinmeyen
kök anahtarlar yine `extra`'da korunur). Tip doğrulaması: `topology`,
`morphing`, `mass_balance` sözlük ya da `None` değilse; `control_surfaces`
liste ya da `None` değilse (ya da öğeleri sözlük değilse) `ValueError`
(Türkçe mesaj).

**`airframe/limit_box.py`:** `tail_volume_ratio` alt sınırı **0.5 → 0.0**
yapıldı (üst sınır 1.2 değişmedi); tailless / uçan kanat tanımları
`validate_limits`'i ihlal etmez. Diğer kutular değişmedi.

Kanıt testleri: `tests/test_schema_aircraft_v120.py` (v1.2.0 şeması: yeni
blokların geçerli/geçersiz örnekleri, enum/aralık/kapalı blok denetimleri,
v1.0.0 örneği + v1.1.0 örneğinin 1.2.0 şemasından geçtiği, v1.2.0 örneği,
`AircraftDefinition` tur/tip testleri), `tests/test_contract_compat.py`
(sürüm ↔ `versions.json`, `required` büyümemesi, v1.2.0 additive/opsiyonel
denetimi, v1.2.0 örneği + `AircraftDefinition` turu, v1.1.0 örneğinin 1.2.0
şemasında geçerliliği, donmuş v1.0.0 örneği). Mevcut
`tests/test_schema_aircraft_v110.py` dosyasına dokunulmadı; v1.1.0 örnek
geçerliliği yeşil kalır (bu dosyadaki v1.1.0'a özgü `x-version` ve "yeni kök
blokları `extra`'da bilinmeyen anahtar" pinleri v1.2.0'nın doğası gereği
eskimiştir; bkz. W11 entegrasyon notu).

### `aircraft_def` ve `autopilot_def` 1.0.0 → 1.1.0 (geriye-uyumlu; 2026-12-23, W10)

W10 sözleşme dalgasında yapılan **minor** sürüm artışları. İki şemanın da
`required` listesi, mevcut alan/enum anlamları ve `contracts/examples/*`
donmuş v1.0.0 örnekleri değişmedi; v1.0.0 biçimindeki belgeler 1.1.0 altında
geçerlidir. Kanıt testleri: `tests/test_contract_compat.py`,
`tests/test_schema_aircraft_v110.py`, `tests/test_schema_autopilot_v110.py`.

**`aircraft_def` 1.1.0** (`schemas/aircraft_def.schema.json`):

1. **`geometry.tail_volume_ratio` gevşemesi:** `exclusiveMinimum: 0` →
   `minimum: 0`. Kuyruksuz (tailless) uçaklarda 0 geçerlidir; negatif hâlâ
   reddedilir. `airframe/definition.py::Geometry` doğrulaması da `< 0` reddeder
   (kutu tarafı `airframe/limit_box.py` A2/EVOL sahipliğindedir; bu wave'de
   dokunulmadı, kutu `tail_volume_ratio` alt sınırı 0.5 olarak kalmıştır).
2. **`morph_genes` opsiyonel bloğu şemaya eklendi:** kapalı blok
   (`additionalProperties: false`), hiçbir gen zorunlu değil; sınırlar
   `airframe.morphology.MorphGenes` ile birebir (`camber` 0–0.09,
   `camber_pos` 0.20–0.60, `thickness` 0.05–0.20, `taper` 0.25–1.0,
   `tip_twist_deg` −10…5). Eksik genler `MorphGenes` varsayılanlarıyla
   tamamlanır (tanım tarafı); bilinmeyen anahtar şemada da tanımda da reddedilir.
3. **Yeni opsiyonel bloklar** (her biri kapalı ve açıklamalı; blok yoksa eski
   davranış):
   - `planform`: `stations[]` (`y_frac` 0–1, `chord_m` > 0, `le_x_m`, `z_m`,
     `twist_deg`, `airfoil`) + `dihedral_deg`.
   - `tails`: `kind` enum'u `conventional | t_tail | v_tail | canard |
     three_surface | tailless`; `hstab_area_m2`, `vstab_area_m2`,
     `canard_area_m2`, `span_m` (≥ 0; tailless'ta 0 geçerli).
   - `propulsion`: `layout` + `units[]` (`position_m` sayı ya da sayı dizisi,
     `thrust_n` ≥ 0, `type`, `count` ≥ 1).
   - `fuselage`: `length_m`, `max_width_m`, `max_height_m` (> 0).
4. **`engine.spool_tau_s` / `engine.sfc_scale`** opsiyonel motor alanları
   olarak şemada açıklandı (`> 0`). `airframe/definition.py` bu iki kolu artık
   `to_dict` çıktısında motor bloğuna yazar (yalnız `None` değilken; `None` iken
   v1.0.0 örnek çıktısı bayt-eşit kalır).
5. **`airframe/definition.py` kayıpsız tur:** `AircraftDefinition` yeni
   blokları `planform`/`tails`/`propulsion`/`fuselage` alanlarında, tanınmayan
   kök anahtarları `extra: dict` taşıyıcısında korur ve `to_dict`'e geri yazar;
   `from_dict(d.to_dict()) == d` (yeni bloklar + spool/sfc + `morph_genes` +
   `extra` dâhil). `base_model` v1.0.0 davranışındaki gibi `to_dict` dışıdır.
   `extra` ayrılmış sözleşme anahtarlarını reddeder.

**`autopilot_def` 1.1.0** (`schemas/autopilot_def.schema.json`):

1. **`gain_schedule`** (opsiyonel): faz adı → kazanç sözlüğü (her fazın değeri
   kazanç adı → sayı sözlüğü).
2. **`limits`** (opsiyonel): kanal adı → sayı ya da serbest limit sözlüğü.
3. **`fcs_blocks`** (opsiyonel): `{id, type, params}` blok dizisi; `id` ve
   `type` zorunlu (boş olamaz), `params` serbest sözlük, blok kapalıdır.
4. **`architecture`** (opsiyonel): serbest mimari etiketi (string).
5. `required` (`name`, `generation`, `family`, `source`), `family` enum'u
   (`pid`, `lqr`, `mpc`, `adaptive`, `px4_param`), `source` enum'u ve mevcut
   `gains`/`structure` blokları değişmedi.

Not: `px4_twin` (A5) tarafında `autopilot_def` turunun yeni alanları koruması
ve `airframe/conversion.py` (A2/PHYS) dönüşümünün yeni blokları taşıması bu
dosyaların sahiplerinin W10 işidir; bu sözleşme dalgası yalnız şema + tanım
turudur.

### `batch_row` ve `queue_job` 1.0.0 (2026-12-22, W6.3)

W6.3 dalgasında, çekirdek 7 sözleşmeye (plan.md §14.3) dokunmadan iki yeni
kök şema dondu. Her ikisi de **yeni kök** ve başlangıç sürümü `1.0.0`'dır
(geriye uyumlu ek; mevcut 7 sözleşmenin `required` listesi, enum'ları ve
`x-version` değerleri değişmedi). Gerekçe: W6 ile kodda/raporda tanımlanan
iki yardımcı biçim (parti CSV satırı ve kuyruk işi görünümü) panel, kuyruk ve
testler arasında paylaşılıyordu; donmuş şemaya terfi ederek tüketicilerin
(kuyruk içe aktarma + panel/test) aynı alan kümesine güvenmesi sağlandı.

1. **`batch_row` 1.0.0** (`schemas/batch_row.schema.json`,
   `examples/batch_row.example.json`): Senaryo partisinin düz CSV satırı;
   `scenarios/batch.py` `CSV_COLUMNS` ile birebir aynı **18 kolon**, tümü
   `string` (sayılar/boolean'lar metin olarak kodlanır: `wind_shear_enabled`
   `0`/`1`, boş hücreler içe aktarmada varsayılan/türetimle dolar).
   `additionalProperties: false`, `required`: 18 kolonun tamamı. Üretici:
   A3 (`rows_to_csv`/`row_to_csv_dict`; `label`/`notes` formül kaçışı, kanonik
   olmayan `phases_json`). Tüketici: A1 (Orkestratör/kuyruk — `parse_csv` ile
   içe aktarma), A10 (test).
2. **`queue_job` 1.0.0** (`schemas/queue_job.schema.json`,
   `examples/queue_job.example.json`): Kuyruk işinin genel görünümü; zorunlu
   **24 çekirdek alan** `QueueStore.list_jobs` özetlerini ve `get_job` tam
   kaydını kapsar (`status` enum'u `JOB_STATUSES`, `outcome` enum'u
   `JOB_OUTCOMES` + `null`; `scenario_brief` 9 zorunlu alan).
   `get_job`'un ek alanları (`scenario_hash`, `def_hash`, `scenario`,
   `summary`, `run_dir`) isteğe bağlıdır; üst düzey `additionalProperties: true`
   ileri alan eklemelerine açıktır. Üretici: A1 (`engine/store.py`
   `_job_brief`/`get_job`). Tüketici: A9 (yönetim paneli), A10 (test).

Kanıt testleri: `tests/test_contracts.py` (9 şema-örnek çifti) ve
`tests/test_w63_contracts.py` (gerçek `generate_batch`/`row_to_csv_dict` +
tmp `QueueStore` akışı: pending, running, done, canceled, failed,
infra_failure, reused).

### `scenario` 1.0.0 → 1.1.0 (geriye-uyumlu; 2026-12-18)

Gece koşumu bulguları (C1/C2/C3) üzerine koordinatör onayıyla yapılan
**minor** sürüm artışı. A1 onay kaydı: koordinatör onayladı (kullanıcı
talimatı: "admin'siz her şey tamamlandı"); tüketen agent etkisi aşağıda
madde madde işlendi ve kanıt testleri merge kapısında koşuldu
(`tests/test_schema_v110.py`).

Değişiklikler (üçü de **opsiyonel**; `required` listesi değişmedi):

1. **`payload.margin_kg` eklendi** (opsiyonel `payload` bloğu, `number >= 0`).
   C1: A2'nin evrim hedef parametresi `payload.margin_kg` sözleşmede yer
   almadığı için ilgili aksiyonlar `pending` kalıyordu (`airframe/evolve.py`
   `TargetSpec`, `metrics/actions.py`). Nokta-adresli hedef adı, şemadaki
   `payload` → `margin_kg` yuvalanmasıyla birebir eşleşir.
2. **`failure.onset_phase` enum'una `descent` eklendi.** C2: enum genişletmesi
   geriye-uyumludur; v1.0.0'daki 5 değerin tamamı geçerli kalmıştır. Bu
   alan yokken alçalma `cruise`'a yaklaşık eşleniyordu
   (`scenarios/mission.py` `PHASE_NAME_TO_ONSET_PHASE`) ve koşumcu
   `runner_jsbsim/flight.py` `_ONSET_PHASE_INDEX` tablosu `descent`'i
   bilmiyordu (tüketici güncellemesi A4 penceresindedir; şema artık engel
   değil).
3. **Opsiyonel `phases` dizisi eklendi** (görev faz detayı; A3'ün
   `PROFILE_CONTRACT` notu). C3: profil izi `profile.json`'da dolambaçlı
   taşıyordu; artık şemada da taşınabilir. Faz adları şema söz dağarcığında
   (`takeoff/climb/cruise/descent/approach/landing`); girişte `name` +
   `duration_s` zorunlu, `altitude_ft/speed_kt/wind_envelope_kt/
   evaluation_gate` opsiyoneldir. Alan yoksa faz detayı üreticinin kod
   tanımında yaşamaya devam eder (v1.0.0 davranışı).

Geriye-uyum kanıtı (gerçek örneklerle, `tests/test_schema_v110.py`):

| Örnek | Kaynak | 1.1.0 şeması |
|---|---|---|
| `contracts/examples/scenario.example.json` | commit'lenmiş v1.0.0 era örnek | **VALID** |
| `tests/data/scenarios_v100_samples.json` (3 senaryo) | `artifacts/gen0_run/scenarios.json` gerçek üretimi | **VALID** |
| `artifacts/gen0_run/scenarios.json` (canlı, gitignore'lu) | gen0 üretimi | **VALID** (varsa) |
| `tests/test_schema_v110.py::SCENARIO_V110` | üç yeni alanla üretilmiş örnek | **VALID** |

Not: `scenarios/` üreticisi (A3) bu sürüme dokunulmamıştır; yeni alanların
dolması A3'ün paralel işine (W2-D) bırakılmıştır.

### `flight_summary` 1.0.0 → 1.2.0 (geriye-uyumlu; 2026-12-18)

W4 plan §2f (A10) kapsamında, koordinatör onayıyla yapılan **minor** sürüm
artışı. İki geriye-uyumlu ekleme tek sürümde birleştirildi (her ikisi de
opsiyonel; `required` listesi değişmedi). A1 onay kaydı: W4 plan §2f görev
kartı koordinatör planına işlenmiştir; kanıt testleri `tests/test_schema_v120.py`
merge kapısında koşulur (W2-E çift-şema deseni, `test_schema_v110.py`
dokunulmadan pin davranışı korunur).

Değişiklikler (ikisi de **opsiyonel**):

1. **`failure_reasons` enum genişletmesi** — `no_touchdown_float`
   (temassız-bitmiş), `goaround_abort` (GA'ya kaçış),
   `shear_energy_unmanaged` (shear-enerji yönetimsizliği). Üretici: A4
   (W4 plan §2a `runner_jsbsim/flight.py` kalıntı reason üretimi); tüketici:
   A7 (RCA kural anahtarları), A9 (timelapse sebep etiketi — opsiyonel).
   Enum genişletmesi geriye-uyumludur: eski 4 değerin tamamı geçerli kalmıştır.
   Kalıntı etiketler `partial_success` altında da taşınabilir (temassız/GA
   uçuşlar failure değildir).
2. **Opsiyonel `touchdown` temas bloğu eklendi** — `{agl_ft ≥0, sink_ms ≥0,
   vc_kt >0, timestamp ≥0}`; blok görünüyorsa dört alan da zorunludur (W2-E
   `payload.margin_kg` deseni). Üretici: A4 (temas algılama penceresi);
   tüketici: A9 (panel4), A7 (ileriye). `vc_kt` sıfır dışıdır: durmuş uçak
   temas anı değildir. Alan yoksa temas ölçümü üretilmemiştir — varsayım yok.

Geriye-uyum kanıtı (çift-şema koşumu; gerçek örneklerle
`tests/test_schema_v120.py`):

| Örnek | Kaynak | 1.2.0 şeması | donmuş 1.0.0 şeması |
|---|---|---|---|
| `contracts/examples/flight_summary.example.json` | commit'lenmiş v1.0.0 era örnek | **VALID** | **VALID** |
| `tests/data/flight_summaries_v110_samples.json` (3 özet) | `artifacts/gen4_run/flight_summaries.json` gerçek üretimi | **VALID** | **VALID** |
| `artifacts/gen4_run/flight_summaries.json` (canlı, gitignore'lu) | gen4 koşumu | **VALID** (varsa) | — |
| `tests/test_schema_v120.py::SUMMARY_V120` | yeni enum + temas bloğu | **VALID** | enum reddedilir (değişiklik kanıtı) |

## Kanıt-Tier Kuralı (ham log dışarıda, özet repoda)

`artifacts/` gitignore'ludur (`.gitignore`: `artifacts/*`); gece koşumlarının
ham logları (CSV, 8 bin satırlık bridge logları, telemetri dökümleri) repoya
GİRMEZ. Ancak "hatasız" ilkesi kanıtsız kapanışa izin vermez; bu yüzden
kanıtlar üç katmana ayrılır:

| Katman | Konum | İçerik | Örnek |
|---|---|---|---|
| 1 — ham kanıt | `artifacts/` (git dışı) | tam log, CSV, JSONL üretimleri | `artifacts/a6_bridge_smoke_full.log` |
| 2 — özet/keyline | `tests/data/proof/` (repoda) | log anahtar satırları, koşum özeti JSON, evidence özeti | `a6_bridge_smoke_keylines.txt`, `a2_mesh_evidence_summary.json` |
| 3 — sözleşme kanıtı | `tests/` (repoda) | şema çift-koşum örnekleri, birim/integrasyon testleri | `tests/data/flight_summaries_v110_samples.json` |

Kurallar:

1. **Katman 2'ye yalnızca ÖZET girer:** tek dosya ≤ ~2 KB hedef; ham satır
   dökümü değil, kanıt satırı (timestamp + olay + sonuç) taşır. Her dosyanın
   kaynağı (artifacts yolu + tarih) aşağıdaki tabloda yazılıdır.
2. **Katman 3 testle bağlanır:** özet dosyası yalnızca onu tüketen bir test
   varsa anlamlıdır (ör. rozet matrisi 28/38 değerleri
   `a2_mesh_evidence_summary.json`'dan gelir;
   `tests/test_timelapse_build.py` bu değerleri pinler).
3. **Kopya sabit yazmak yasaktır:** kanıt değerleri (G_LIMIT gibi eşikler,
   enum adları) şemadan/A7 sabit modülünden import edilir; özet dosyaları
   yalnızca ölçüm sonuçlarını taşır.

`tests/data/proof/` mevcut içerik ve kaynakları:

| Dosya | Kaynak (artifacts) | Ne taşır |
|---|---|---|
| `a6_bridge_smoke_keylines.txt` | `artifacts/a6_bridge_smoke_keylines.txt` (2026-12-18) | JSBSim↔PX4 çift-sim boot smoke kanıt satırları (TCP 4560, SYS_AUTOSTART=22000, RC=124 timeout) |
| `a2_mesh_evidence_summary.json` | `artifacts/a2_mesh_evidence/mesh_evidence_summary.json` (2026-12-18) | A2 mesh_export gerçek koşum: 28 düğüm/38 kesim, optimize_wing converged (10 iter, %43.3 iyileşme) |
| `a4_flare_fix_flight_summary_m42-000000.json` | `artifacts/a4_flare_fix/smoke42_post/flight_summary_m42-000000.json` | W4-A4 flare düzeltme sonrası m42 özeti (full_success, max_g 2.472, sink 0.615) |
