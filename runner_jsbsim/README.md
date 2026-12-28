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
- **Tüketir:** `aircraft_def.json` (A2; parametrik gövde tanımı → Tier-1
  JSBSim varyantı, B1), `aircraft.xml` (A2; sözleşme alanı, Tier-1'de bilgi
  amaçlı), senaryo kayıtları /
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
| `runner.py` | `Tier1Runner` (`workers=5`, `batch_size=4` — W12.4 varsayılanı, önce 512; `timeout_s=120.0`), `chunked`, `plan_batches`, `summarize`, `worker_entry`, `main` (CLI: `--smoke-gen --twin real|fallback`) |
| `flight.py` | `run_flight` — gerçek tek-uçuş JSBSim koşumu (120 Hz fizik + ikiz mod-ayrıklı: `fallback` 100 Hz prob / `real` komut tüketimi + Gen-0 taban yedeği + `cruise_speedup` seyir sıkıştırması + opsiyonel `aircraft_def` tanım-bazlı varyant modeli), `prepare_aircraft_variant`, `variant_cache_key`, `variant_cache_root`, `VARIANT_CACHE_ENV`, `DEFAULT_AUTOPILOT_DEF`, `DRIVABLE_FCS_CHANNELS` |
| `smoke.py` | `run_smoke` (f16 + reset00 yönetimsiz smoke koşumu), `Tier1CostEstimate`, CLI — Faz 1 hız ölçümü (plan.md §11) |
| `profile.py` | `run_scaling_profile` (bütçe-farkındalıklı gerçek paralel ölçekleme eğrisi), `extrapolate` (1M saat + iyileşme % + doygunluk), CLI — plan.md §10 kalibrasyonu |
| `_lazy.py` | `require_jsbsim()` — tembel import; jsbsim yoksa Türkçe `ImportError` |

## Batching ve paralelleştirme (gerçek, plan.md §11)

1. `plan_batches` havuzu 5 işçiye (plan.md §2 karar 24: 5 çekirdek → 5
   süreç) dengeli dilimlere böler; bölünmeyen artış son dilimi kısaltır.
2. `Tier1Runner.run` `multiprocessing.Pool(processes=workers)` açar;
   giriş noktası modül seviyesindeki `worker_entry`'dir (pickle
   edilebilirlik şartı).
3. Her işçi dilimini `chunked(dilim, batch_size=4)` ile porsiyonlar (W12.4:
   varsayılan porsiyon 4, önce 512 — `plan_batches(250, workers=12)` dilimi
   21 senaryo → 4+4+4+4+4+1 görevleri; 512'de 21 uçuşluk tek görev ~150–250 sn
   sürüp 120 sn watchdog'a takılıyordu); her porsiyon ayrı bir havuz görevi olur.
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
- **Stub:** yok — `PX4Twin.step` gerçek kontrol yasasıdır (A5 teslimi,
  2026-12-17: 6 kanal `[−1,1]`/throttle `[0,1]`, `STATE_KEYS` durum
  sözlüğü). Koşum yine de savunmacıdır: `NotImplementedError` (stub
  ikiz) → `twin_stub=True`, `ValueError` (ikiz hesap hatası) →
  `twin_fault=True` ile Gen-0 taban otopilotuna kalıcı kilitlenir;
  placeholder'a elektronik sonuç ÜRETİLMEZ.

## Gerçek Koşum (Faz 1, plan.md §6 Tier-1)

`flight.run_flight` tek bir senaryoyu gerçek JSBSim fiziğiyle uçurur:
`f16` + `reset00` (pistten kalkış), kütle senaryonun `mass_kg`'ine göre
yakıt tanklarıyla enjekte edilir (taban 3.000 lb; yakıt=0 → itki=0
örnekleri bozmasın), motor ilk adımda çalıştırılır. Kontrol zinciri:

- **PX4 ikizi** (`PX4Twin.from_definition` → `step`) mod-ayrıklı çağrılır
  (bkz. "İkiz Modları"): `fallback` (varsayılan) 100 Hz prob, dönüş
  yok sayılır; `real` her fizik adımında çağrılır ve dönüşü tüketilir.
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

## Tanım-bazlı JSBSim modeli (B1 — `aircraft_def` parametrik varyant)

W8 analizi kök nedeni: Tier-1 uçuşu `aircraft_def`'i hiç kullanmıyordu
(`FGFDMExec(None); load_model("f16"); load_ic("reset00", True)`); geometri/
airframe evrimi uçuşu değiştiremiyordu. B1 bunu bağlar:

- **API (geriye uyumlu):**
  `run_flight(scenario, autopilot_def=None, *, telemetry_path=None,
  use_twin_commands=False, cruise_speedup=1.0, aircraft_def=None)`.
  `Tier1Runner.run(..., *, telemetry_dir=None, use_twin_commands=False,
  cruise_speedup=1.0, cancel_dir=None, aircraft_def=None)` (keyword-only;
  `cancel_dir` 7. konumsal argüman olarak kalır).
  `worker_entry(batch, aircraft_xml_path, autopilot_def, telemetry_dir=None,
  use_twin_commands=False, cruise_speedup=1.0, cancel_dir=None,
  aircraft_def=None)` — 8. konumsal argüman `aircraft_def`; havuz
  `apply_async` argüman listesinin 8. elemanı (7 parametreli eski sahte
  girişler etkilenmez; giriş imzası bir kez okunur).
  `engine.worker._process_group` `normalize_def_bundle` sonucundaki
  `aircraft_def`'i YALNIZ `run` imzası `aircraft_def` ya da `**kwargs` kabul
  eden runner'a `aircraft_def=` ile geçirir (`_runner_accepts_param`;
  eski sahte runner'lar etkilenmez). `aircraft_xml_path` hâlâ bilgi
  amaçlıdır (Tier-2/geriye uyum); Tier-1 modelinin kaynağı `aircraft_def`'tir.
- **`aircraft_def=None` (varsayılan):** eski stok davranış birebir —
  paket-içi `f16` + `reset00`; `prepare_aircraft_variant` çağrılmaz,
  `result["aircraft_id"] == "f16"`, `aircraft_variant` bloğu yoktur.
- **`aircraft_def` sözlük:** `AircraftDefinition.from_dict` (şema
  doğrulaması; eksik/geçersiz alan → Türkçe `ValueError`) →
  `prepare_aircraft_variant` → `export_f16_variant(definition, tmp_dir,
  reset_name=jsbsim_model_name(definition), aero_scaling=True,
  engine_patch=<uygulanabilir>)` + `verify_variant` self-check →
  `manifest.json` → atomik rename. Yükleme:
  `fdm.set_root_dir(jsbsim paketi)` + `fdm.set_aircraft_path(<varyant
  dizini>)` + `fdm.load_model(<model>, False)` +
  `fdm.load_ic("reset_<model>", True)` (varyant reset dosyası yoksa stok
  `reset00` adına düşülür; model dosyası yoksa/`load_model` False → Türkçe
  `RuntimeError`). Varyant dizini self-contained'dır (uçak XML + reset +
  `engine/` + `Systems/`).
- **Motor yaması kapısı:** `export_f16_variant(engine_patch=True)` motor
  kollarını `xml_export` evrim bantlarına karşı doğrular (toplam itki ölçeği
  `count × max_thrust_n / 129000 N`: **0.30–1.60** (W12.1; 38.7–206.4 kN),
  spool 1.6–2.6 sn, sfc 0.7–1.4; yalnız turbofan). W12.6 güncel varsayılan
  tanım `default_aircraft_definition()` = `AircraftDefinition.example()`
  (2×76000 N = 152 kN) toplam ölçek **1.178295 ile bant içidir**; motor
  dosyası motor başına 0.589147 ölçekle yamalanır (`milthrust`/`maxthrust`,
  `tsfc`/`atsfc`, `bypassratio`; manifest `engine_patch` bloğu kanıtlanır).
  Bant dışı tanımda (ör. tek motor 1×20000 N = 0.155039; eski 0.7–1.3 bandı
  ve 1×76000 = 0.589 W12.1 döneminde bant dışıydı — tarihsel) **yalnız motor
  dosyası yaması atlanır**: varyant yine tanım-bazlı üretilir
  (geometri/kütle/CG/gear + VLM aero ölçekleme),
  `manifest.variant_cache.engine_patch_applied=false` +
  `engine_patch_skip_reason` ve dönen `aircraft_variant` `engine_patch=false`
  + `engine_patch_skip_reason` bunu açıkça yazar; stok f16'ya dönüş YOKTUR.
- **Hata felsefesi:** `aircraft_def is None` dışında stok `f16`'ya fallback
  YOKTUR. Export hatası (VLM/AeroSandbox yok, şablon bozuk, bağımlılık
  eksik), doğrulama hatası veya yükleme hatası açık Türkçe
  `ValueError`/`RuntimeError` fırlatır; havuz/watchdog bunu porsiyon
  düşmesi olarak görür (sessiz yanlış modelle uçuş olmaz).
- **Önbellek:** kök `EVO_VARIANT_CACHE` ortam değişkeni ya da
  `<repo>/artifacts/w6_variants/` (gitignored). Anahtar
  `variant_cache_key(aircraft_def, engine_patch=...)`:
  `sha256(canonical_json({cache_schema, export={aero_scaling, engine_patch},
  exporter_sha256 (airframe/xml_export.py), aircraft_def}))` — tanımın TAM
  sözlüğü (içsel `engine.spool_tau_s`/`sfc_scale` dâhil), export seçenekleri
  ve export kodu imzası dâhil. Dizin `<kök>/<hash>/` (`<model>.xml`,
  `reset_<model>.xml`, `engine/`, `Systems/`, `manifest.json`). Yazım
  yarış-güvenlidir: export geçici `.tmp-<hash>-*` dizinine yapılır,
  doğrulanır, `os.rename` ile atomik yayınlanır; aynı anda export eden
  ikinci süreç `OSError` alır, hedef geçerliyse kendi tmp dizinini silip
  hazır dizini kullanır (`race_lost=True`), artık tmp dizin bırakmaz.
  İkinci çağrıda export/verify tekrarlanmaz (`from_cache=True`,
  `export_s=0.0`; ölçüm ~0.0007-0.0009 sn, ilk export ~0.05-0.13 sn sıcak /
  ~1.0-2.5 sn AeroSandbox ilk yükleme dâhil).
- **Varyant kütle/yakıt hesabı (toplam kütle = senaryo `mass_kg`; stok yol
  DEĞİŞMEZ):** stok yolda (`aircraft_def=None`) yakıt hâlâ
  `clamp(mass_kg·2.20462 − DRY_LBS=17630, MIN_FUEL_LBS=3000, TANK_INT+TANK_EXT=12954)`
  ve `mass_real = (DRY_LBS+fuel)·0.45359237` formülüyle birebir eskisi gibi
  hesaplanır (ek `run_ic` yok). Varyantta boş ağırlık JSBSim'den ölçülür:
  `load_ic` sonrası, `run_ic` ÖNCESİ `inertia/weight-lbs` (JSBSim 1.3.3'te
  tank yakıtı `run_ic`'e kadar ağırlığa katılmaz; değer boş gövde + varsa
  pointmass'lerdir: örnek 6400 kg → 14109.5848 lb, çapa 7900 kg →
  17416.5187 lb) ve tanımın `mass.empty_kg` değeriyle (`/0.45359237`;
  tolerans `max(1 lb, %1)`) çapraz kontrol edilir; çelişki açık Türkçe
  `RuntimeError`'dır. (Tankları sıfırlayıp `run_ic()` çağırmak da aynı boş
  ağırlığı verir; ancak ikinci bir `run_ic` JSBSim'in özellik kataloğunda
  görünmeyen iç durumunu kaydırdığından aynı kütleyle farklı yörünge üretir
  — ölçüm: tek `run_ic` G 3.7407 vs çift `run_ic` G 3.6126, aynı 11903 kg —
  bu yüzden kurulum stokla aynı tek `run_ic` akışındadır.) Yakıt:
  `fuel = clamp(mass_kg·2.20462 − empty_lbs, 3000, 12954)`, tank dağıtımı
  aynı (int 6972 / ext 5982, ikişer tank); `run_ic` sonrası toplam ağırlık
  JSBSim'den (`inertia/weight-lbs`) okunur ve `empty_lbs + fuel` ile
  tutarlılığı denetlenir. Tank tavanı/alt sınır hedefe yetmezse kırpım
  `aircraft_variant.mass` bloğunda açıkça yazılır: `empty_mass_kg`,
  `empty_mass_lbs`, `fuel_lbs`, `target_mass_kg`, `mass_actual_kg`,
  `mass_delta_kg`, `clamped`, `clamp` (`"min_fuel"` | `"max_tank"` | `null`).
  Ham dönüşte `mass_real_kg` varyantta artık gerçek toplam kütledir;
  `fuel_end_lbs` = uçuş sonu ağırlık − varyantın ölçülen boş ağırlığı (stokta
  − `DRY_LBS`). `flight_result` şemasına yeni alan EKLENMEZ (şema dosyasında
  `additionalProperties` kısıtı yok; yine de kütle ayrıntısı yalnız ham
  dönüşteki `aircraft_variant.mass` + `mass_real_kg`/`fuel_end_lbs` ile
  taşınır).
- **Sonuç alanları (mevcut alanlar kırılmaz, `flight_summary` şeması
  DEĞİŞMEZ):** ham dönüşte `aircraft_id` (stok `"f16"`, varyant
  `definition.aircraft_id`) ve varyantta `aircraft_variant`
  (`model`, `cache_key`, `out_dir`, `reset_ic`, `from_cache`, `export_s`,
  `engine_patch`, `engine_patch_skip_reason`, `aero_scaling`,
  `engine_patch_manifest`, `mass`). `flight_result` (telemetri istendiğinde):
  `aircraft_id` serbest metin (şemada `minLength: 1`, enum yok) stokta
  `"f16"`, varyantta `definition.aircraft_id`; varyantta ek olarak
  `aircraft_model` + `aircraft_def_hash`. Telemetri CSV başlığı/meta satırı
  ve `summarize` özeti değişmez.
- **XML/metrics notu (dürüst sınır):** `aircraft_def` geometrisi (örnek
  taban 9.96 m / 27.87 m²) stok `f16.xml` `<metrics>` değerlerinden farklıdır
  (stok `wingspan=30 ft=9.144 m`, `chord=11.32 ft`, `wingarea=300 ft²`);
  export `Pilot` pointmass'ını kaldırır (stock 17630 lb → tanım
  `mass.empty_kg`). Bu yüzden "kimlik çapası" tanımı bile (aero ölçek 1,
  motor bayt-özdeş) stokla birebir aynı uçmaz — ölçüm §"B1 ölçümü".
- **B1 ölçümü (4 senaryo `g42-000000..3`: rüzgâr 0/20 kt, yön 90°,
  none/engine; 12 t; fallback; kütle düzeltmesi sonrası):** stok 4/4
  beklendiği gibi (`partial/full/partial/full`, G 3.08/3.06/3.10/3.01, temas
  batışı 0/0.014/0/0.031 m/s). Varyantlarda toplam kütle artık 12000 kg'a
  sabitlendi (örnek: boş 6400 kg + 12345.9 lb yakıt; çapa: 7900 kg +
  9038.9 lb; ikisi de ±1 kg içinde 12000 kg, kırpım yok). Buna rağmen
  varyantlar stoktan belirgin farklı iniş üretiyor: çapa `g42-000001`
  `full_success` G 3.612 / batış 2.302 m/s / vc 201.9 kt, `g42-000002`
  `failure(crash)` batış 7.893 m/s, `g42-000003` `failure(hard_landing)`
  G 6.184 / batış 4.693 m/s; örnek `AircraftDefinition.example()` 4/4
  `failure` (`crash`/`hard_landing`/`crash`/`hard_landing`, G 3.88-7.40,
  batış 2.37-5.65 m/s; motor yaması bant dışı → atlandı). Kütle düzeltmesi
  örnek varyantın toplamını ~10403 → 12000 kg'a taşıdı (g42-000001
  `hard_landing` G 8.537→7.404, batış 4.998→5.655 m/s): kütle farkı hesabı
  düzeltmiştir, ancak varyant-stok iniş farkının ana kaynağı kütle değil
  `<metrics>` patch'idir (chord 11.32→9.18 ft = ~−%19 pitch moment ölçeği,
  wingspan 30→32.68 ft) — bu `airframe/xml_export` patch kapsamının dürüst
  sınırıdır. VLM ölçekli geometri varyantı (+%15 alan, +%10 açıklık)
  çapaya göre `g42-000003`'ü `full_success`'e (G 3.534, batış 0.996 m/s,
  vc 193.1 kt), `g42-000002`'yi `partial_success`'e (go-around, sapma
  143.6 m) taşır; motor +%5 varyantı (129→135.45 kN,
  `engine_patch.identity=false`, milthrust 17800→18690) çapadan farklı
  sonuç verir (g42-000001 `hard_landing` G 5.016 / batış 3.173 m/s;
  g42-000003 `full_success` batış 2.262 m/s). Ayrıntılı 4 senaryo tablosu:
  W9 B1 raporu + `tests/test_flight_variant.py`.

## Go-around = yarı başarı politikası (plan.md §2 karar 9, 2026-12-18)

INIS fazında her fizik adımında KABA go-around kararı değerlendirilir
(KABA kural; Faz 4'te rafine). Tetik (hepsi aynı anda değil, VEYA):

| Koşul | Eşik (sabit) | Gerekçe |
|---|---|---|
| Enine-iz sapma | `abs(cross) > GA_DEVIATION_M` (200 m) | pist yarısı genişlik sınırı: iniş sürülürse `runway_exit` kaçınılmaz |
| Kararsız batış | flare penceresinde (100-150 ft) pencere batışı `> GA_SINK_MS` (6,0 m/s) | kaza-eşdeğeri batış; flare kurtaramaz |
| Enerji kaybı | `vc < GA_MIN_SPEED_KT` (130 kt) | INIS konfigürasyonunda stall-marjı altı |

Koruyucular: karar tabanı `GA_MIN_AGL_FT` (100 ft) altında go-around
DENENMEZ (inişe karar verilmiştir; normal iniş/kaza yolu sürer) ve kalan
gaz kapasitesi `GA_MIN_THRUST_CAP` (0,20; motor severity ≳ 0,6) altındaysa
DENENMEZ (tırmanış sürdürülemez). Tetiklenince otopilot
`GO_AROUND_DURATION_S` (60 sn) boyunca güvenli tırmanışa döner (kalan itki
kapasitesi + sınırlı burun yukarı `GA_THETA_RAD`/`GA_THETA_LOW_RAD`, takım
geri — kilitli takım hariç — süruptör toplanır) ve görev o pencerenin
sonunda kapanır: **tırmanış→devre→yeniden yaklaşma YOKTUR**; karar 9'un
"nihai hâlâ iniş zorunlu" şartı Faz 4'te rafine edilir. Go-around
penceresinde taban otopilot yetkiyi devralır (`real` modda ikiz komutları
tüketilmez — güvenlik önceliği). Sonuç eşleme: go-around uçuşu
`partial_success` (yarı başarı; tam başarı sayılmaz), tırmanışta yere
temas = kaza (takım geride), itki yoksa tırmanış gerçekleşmez → normal
failure yolu. Kayıt: koşum dönüşünde `go_around` (bool) ve `ga_reason`
(`deviation`/`sink_rate`/`low_speed`) izleme alanları.

## Arıza enjeksiyonları — derinleştirme (plan.md §2 karar 4, 2026-12-18)

| Arıza | Eski (kaba) | Yeni (derinleştirilmiş) |
|---|---|---|
| `engine` | anlık `%0 → thr_cap = THR_MIL·(1−sev)` | **spool-down**: itki kapasitesi `ENGINE_SPOOL_TAU_S` (1,8 sn) zaman sabitiyle ~3-6 sn'de kalıntıya (1−sev, taban %5) söner — F100 sınıfı turbofan rotor ataleti; restart yok |
| `flap_gear` | `sev > 0.3` → takım INIS'te hiç inmez | mekanik süreç: `sev ≥ 0.5` kol arıza anındaki konumda **donar** (davranış eskisiyle aynı: yukarıda kalır); `0.3 < sev < 0.5` takım uzaması **2-4 sn rampa** (`FLAP_GEAR_DELAY_*`, şiddet arttıkça yavaş); `sev ≤ 0.3` normal |
| `cg_shift` | anlık `e_cmd += 0.08·sev` sıçrama | **üstel rampa** (`CG_SHIFT_TAU_S` = 1,5 sn): yük kayması darbeler arasında sıralı yayılır; büyüklük yine senaryodan (0,08·sev) |
| `sensor_noise` | yalnız inner-loop kanallarda sabit-ölçekli gürültü | gürültü `severity` ile ölçekli (mevcut tablo korunur) + **baro irtifa (15 ft) ve hız (2 kt) kanalları eklendi**; konum gerçeği (agl/enlem/boylam) temiz kalır — temas algılaması kirletilmez. Yeni kanal çizimleri RNG akışının SONUNA alınır: eski senaryolarda mevcut gürültü dizisi birebir korunur |

Flap notu: f16 modelinde TEF/LEF harici komutsuzdur (`drivable=False`,
gear-wow ile otomatik planlanır) — flap kilitlenmesi mekanik kol
(`gear/gear-cmd-norm`) üzerinden modellenir; kanal-bazlı flap modeli Faz 4
işidir. Şema uyumu: `flight_summary`/`flight_result` şemaları DONMUŞTUR;
tüm yeni davranış iç süreç + mevcut alan değerleriyledir.

### Doğrulama kanıtı (2026-12-18, `--smoke-gen` seed=42, fallback)

- `m42-000000` (temiz): **bayt-bayt ÖZDEŞ** (eski artefaktla `diff` 1/1
  IDENTICAL) — temiz uçuşa yeni kod yolu dokunmaz.
- `m42-000001` (engine sev 0,80): **bayt-bayt ÖZDEŞ** — spool-down'ın
  kalkış fazındaki farkı seyir/alçalma uzunluğunda silinir; outcome aynı.
- `m42-000002` (sensor_noise sev 0,29): outcome aynı sınıf
  (`failure/hard_landing`); baro/hız gürültüsü flare'i hafif kaydırır
  (batış 4,38 → 2,28 m/s) — "RNG akışı yeniden hizalanması" etkisi
  beklenen ve belgelenmiş davranıştır (bkz. seyir sıkıştırma notu).
- jsonschema: 3/3 `flight_summary` + 3/3 `flight_result` VALID; ruff
  temiz; pytest 206/206 (görev metnindeki 198 sayısı güncel değil).
- Go-around tetiklenme (seed=7, 12 senaryo grid): fallback 4/12
  (3'ü `partial_success`, 1'i tırmanamayıp yine `failure/crash` —
  GA kaza ikamesi değildir); `real` modda rüzgârlı senaryolarda sapma
  tetiklemeli 10/12 (2'si motor itki şartıyla GA'sız, eski outcome'unu
  korur). Detay tablo görev raporundadır.
- **Batış tanımı (`sink_rate_ms`):** temas anı dikey hızı — temas
  etmeden hemen önceki ~0,2 sn (24 fizik adımı) penceresinin ortalama
  dikey hızı, m/s, **aşağı pozitif** (flight_summary şeması: "yaklaşma/
  iniş anındaki maksimum alçalma hızı"). Faz-4+ dalış zirvesi (~47-53
  m/s) ayrı izleme alanıdır (`dive_sink_ms`) ve sözleşme alanına akmaz.

### CLI

```bash
python -m runner_jsbsim.runner --smoke-gen            # 3 senaryo (seed=42)
python -m runner_jsbsim.runner --smoke-gen --count 5 --seed 7
python -m runner_jsbsim.runner --smoke-gen --workers 3
python -m runner_jsbsim.runner --smoke-gen --twin real
python -m runner_jsbsim.runner --smoke-gen --cruise-speedup 4
python -m runner_jsbsim.runner --smoke-gen --telemetry --out-dir artifacts/smoke_gen
```

Çıktılar `--out-dir` altına yazılır: her senaryo için
`flight_summary_<id>.json` (Draft 2020-12 şema doğrulaması geçer) ve
`--telemetry` ile `telemetry/<id>.csv` (100 Hz) + `<id>.flight_result.json`
(`flight_result` şeması geçer). Konsola Türkçe özet satırları ve toplam
duvar süresi yazılır.

### Referans koşum (seed=42, 3 senaryo, 2026-12-17)

| Senaryo | Rüzgâr | Kütle | Arıza | Sonuç | max G | Sapma | Batış (temas) |
|---|---|---|---|---|---|---|---|
| `m42-000000` | 0 kt | 6.400 kg | yok | `failure` (hard_landing) | 2,47 | 2,1 m | 3,23 m/s |
| `m42-000001` | 1,5 kt | 7.551 kg | cg_shift | `full_success` | 2,50 | 4,2 m | 0,85 m/s |
| `m42-000002` | 24 kt | 10.513 kg | sensor_noise | `failure` (hard_landing) | 2,77 | 17,3 m | 4,38 m/s |

Not (batış düzeltmesi, 2026-12-17): ilk teslimattaki tabloda "Batış"
sütununda tek-örnek temas değeri (2,44/0,42/3,97) yazıyordu; CLI ise aynı
etiketle faz-4+ dalış zirvesini (46,98/52,84/50,24) basıyordu — iki kaynak
karışmıştı. Kök çözüm: `sink_rate_ms` artık her yerde temas öncesi ~0,2 sn
pencere ortalamasıdır (3,23/0,85/4,38); dalış zirvesi `dive_sink_ms`
izleme alanına taşındı. outcome/max G/sapma değişmedi (regresyon 3/3
IDENTIK).

Uçuş başına ~7-10 sn duvar süresi (120 Hz, 91.200 adım); 3 senaryo sıralı
~24 sn, 3 işçiyle ~15 sn. Gen-0 beklentisiyle uyumlu seyir: sakin hava
inişi tamamlanır (bir senaryo `full_success`), vasıflı taban otopilotun
flare hattı iki senaryoda `hard_landing` (G > 3.0) verir — kaza yoktur,
kapı ihlalleri (ör. ALCALMA 3000 fpm) izlemede raporlanır.

## Varyant-adaptif flare (v1.1 flare, 2026-12-18)

### Kök neden (ölçülmüş)

Evrimleşmiş varyant koşumları (gen_001+) gerçek modda uçar: ikiz her
fizik adımında 6 kanalı da yazar. Taban otopilotun batış-servolu flare
yasası FCS'e normal yoldan ulaşamaz — ikizin pitch/gaz yasalarının
batış-hedefli flare hattı yoktur. Ölçüm (`gen1_run`, m44 üçlüsü): flare
penceresine (45 ft) 3,05–3,14 m/s batışla GİRİLEN üç uçuş da temasa
~2,0 m/s ile oturup `hard_landing` üretti (2,096/1,969/2,099 m/s;
land_nz > 3,0 g). Kazanç deltası boştu (`gains_delta={}`) — sorun
kazançta değil, flare kapsamıydı: kapı açılıyor AMA komutu ikiz eziyordu.

İkinci kopukluk kapıda: eski açılış koşulu `agl < 45 ft VE batış > 2,2
m/s` DAR-NİYET eşiğiydi. Pencerede 1,9–2,2 m/s ile yumuşak gelen
profiller kapıyı hiç açtırmıyor; flare servis hedefi zaten
`FLARE_SINK_TARGET_FPS = 3,0 ft/s ≈ 0,91 m/s` (sıfırdan büyük) olduğundan
eşiğin koruma işlevi yoktu — batış-servosu hedefe kendi çeker.

### Değişiklik (yalnız `runner_jsbsim/flight.py`)

1. **AGl-birincil kapı, iki katman** (`_BaselineAutopilot.step`):
   - *Yumuşak giriş (yeni kapsam):* yaklaşımın İLK pencere girişinde
     (agl < 45 ft, henüz flare etkin değilken) kapı EŞİKSİZ açılır
     (tek-atımlık `_flare_used` bayrağı).
   - *Dik giriş / yeniden silahlanma (eskisiyle birebir):* pencere
     girişinde batış > `FLARE_REARM_SINK_MS` (2,2 m/s — eski
     `FLARE_ENGAGE_MIN_SINK_MS` sabitinin yeniden adlandırılmış rolü)
     kapıyı eskisi gibi açar. Balloon (pencere üstüne yüzen) adımlar
     latch'i düşürür; yeniden silahlanma dik batış şartına döner — bu,
     dik-girişli taban profillerinin bayt-uyumunu koruyan enerji
     ayrıştırıcıdır (ölçüm: eşiksiz yeniden silahlanma m43-000001'i
     4,285 → 7,277 m/s kaza kaydırdı; iki katman geri aldı).
   - *Latch:* kapı açıldıktan sonra flare_active sürdüğü sürece TUTULUR
     (kapı titremesi/chatter koruması); flare rejimi dışına çıkışta
     (temas / faz değişimi / go-around) sıfırlanır.
2. **Gerçek modda flare yetki devri** (`run_flight`): flare penceresinde
   (latch açık, temastan önce, go-around DEĞİL) taban yasasının
   FİLTRELİ elevator komutu (`flare_servo_cmd`) ve rölanti gaz komutu
   (`flare_thr_cmd`) ikiz yazımlarından SONRA ilgili kanallara yeniden
   yazılır. Yalnız elevator yetmiyor: gaz devri olmadan uçak takım
   yüksekliğinde ~195 kt GÜÇLÜ süzülmede kalıp temasa geçemiyordu
   (ikizin gaz yasasının flare/rölanti hattı yok). Yatay kanal ve
   süruptör ikizde kalır (sapma koruması kesilmez). Go-around
   penceresinde devir YOKTUR (GA'da taban zaten tam yetkidedir; flare
   kapısı GA'da açılmaz) — GA politikası (batış > 6 m/s, sapma > 200 m,
   hız < 130 kt) hiç tetiklenmez.

### Şema v1.1.0 tüketimi

- `failure.onset_phase = "descent"`: `_ONSET_PHASE_INDEX`'e `"descent": 3`
  eklendi (ALCALMA, `FULL_MISSION[3]`); `run_flight` satırı
  `_ONSET_PHASE_INDEX.get(onset, 99)` aracılığıyla arıza etkilerini
  alçalma fazından itibaren enjekte eder. Legacy `"approach": 3` /
  `"landing": 4` değerleri 5-fazlı eski dizilimin donmuş kalıntısıdır ve
  v1.0.0 senaryolarının bayt-uyumu için DEĞİŞTİRİLMEDİ (yalnız yeni enum
  değeri eklendi). Kanıt: aynı senaryonun `approach` ↔ `descent`
  onset'lu ikiz koşuları birebir aynı sonucu verir (ikisi de 3'e
  bağlanır; 99'a düşseydi sonuçlar ayrışırdı).
- `payload.margin_kg` (opsiyonel): üretici semantiği
  `margin_kg = round(mass_kg − MTOW, 3)` TÜRETİMİDİR — `mass_kg` marjı
  zaten içerir; marj aşırıyükün beyanıdır, EK YÜK DEĞİLDİR. Tüketim bu
  yüzden DOĞRULAMADIR: alan varken tip/aralık zorlanır (negatif/NaN/inf →
  Türkçe `ValueError`), kütle hattı her koşulda `mass_kg` ile aynıdır.
  Naif "ekleme" çifte sayımdır ve ölçüldü: m43-000001 (13.296 kg,
  marj 1.296) ekleme ile 14.592 kg'a çıkar, kaza batışı 4,285 → 7,277
  m/s kayar — taban uçuşu bozar; ekleme reddedildi. Alan yokken davranış
  bayt-bayt bugünkü gibidir (arka-uyum).

### Önce / sonra (m44 üçlüsü, `gen_mission_scenarios(3, seed=44)`, real mod)

| Senaryo | ÖNCE (eskî kapı + devirsiz) | SONRA (AGl-birincil + yetki devri) |
|---|---|---|
| `m44-000000` (temiz, 6.400 kg) | `failure` hard_landing, batış 2,096 m/s | **`full_success`**, batış 0,427 m/s, sapma 0,1 m |
| `m44-000001` (7.055 kg) | `failure` hard_landing, batış 1,969 m/s | **`partial_success`** (temas yok — bkz. not) |
| `m44-000002` (7.342 kg, engine sev 0,627) | `failure` hard_landing, batış 2,099 m/s | **`partial_success`** (temas yok — bkz. not) |

Not (kalıntı): iki kısmi sonuç, ikizin yaklaşma enerjisinin flare
yasasının zarfının dışında olmasıdır — flare penceresinde 204–216 kt
(taban yaklaşması 140–150 kt) ile gelen uçak 5,6 ft temas eşiğinde takımı
yalnız ~0,02–0,03 ft sıkıştırıp sekiyor; değişiklik-öncesi taban
telemetrisi (m43-000000) da eşeğin 0,01 ft kıyısından geçiyor. Kalıntı
batış-eşik ihlali DEĞİL: failure/hard_landing YOK, temas nz tepesi
1,59 g'ın altında (önce/sonra aynı), outcome full/partial. Kalıcı çözüm
ikizin yaklaşma hız yasasıdır (px4_twin — A5 sahipliği) veya
yaklaşma-fazı enerji devri (bu görevin kapsamı dışı).

### Doğrulama özeti (2026-12-18)

- `ruff check .` temiz; `pytest` **226/226** (206 + 20 pin değişmedi).
- **Taban bayt-uyumu:** m43 üçlüsü fallback, değişiklik-öncesi koşumla
  `fc` İÇERİK ÖZDEŞ (0,615 full / 4,285 crash / partial).
- **`--smoke-gen` (seed=42, fallback): 3/3 `full_success`**, batış
  0,61 / 0,61 / 0,63 m/s — taban bandı korundu.
- **m44 real:** failure 3/3 → 0; full/partial/partial; temas batışı
  0,427 m/s (≤ 1,5 bandı).
- **Determinizm:** aynı seed çift koşum `fc` İÇERİK ÖZDEŞ.
- Yeni sabit: `FLARE_REARM_SINK_MS = 2.2` (eski
  `FLARE_ENGAGE_MIN_SINK_MS`'in yeniden silahlanma rolü; açılış eşiği
  rolü kaldırıldı). Kaldırılan sabit: yok (yeniden adlandırma + rol
  ayrımı).

## W7-C1 uçuş kalitesi — kalkış geçişi ve G sıçramaları (2026-12-22)

Kök neden (ölçüm): ikiz `real` modda faz 0 hız PI'ı uçağı pistte 180.6 kt'de
tutuyor, uçak rotasyona giremiyordu; t=40 s sabit zamanlı faz 1 geçişi takımı
yerde toplayıp gövdeyi düşürüyordu (zirve |nz| 4.4–5.3 g, AGL 2.4 ft, faz 1).
Kontrolcü tarafı düzeltmeleri `px4_twin/controller.py` + `px4_twin/README.md`
"W7-C1" bölümündedir (faz 0 hız PI'ı kapalı; faz 1 yerde/200 ft altında kalkış
yasası + 200–600 ft bumpless harman; kalkış yuvarlanmasında aileron 0.10).

`runner_jsbsim/flight.py` değişiklikleri:

1. **Takım WOW/AGL koruması:** faz < 5'te `gear_cmd = 0.0 if agl > 150 else
   1.0` (eski `phase < 5 → 0.0` sabit zamanlı faz geçişi uçağı yerde
   yakalarsa takımı çekip gövdeyi yere düşürüyordu). 150 ft eşiği faz 0'ın
   kendi takım-topla kuralıyla aynıdır; normal uçuşta uçak 40 s'de bu eşiğin
   üstündedir.
2. **Opsiyonel `gear_up` ikiz anahtarı:** `_read_state` `gear/gear-cmd-norm` ve
   `gear/gear-pos-norm` < 0.5 ise `gear_up=1.0` üretir; `_twin_state` bunu
   `STATE_KEYS` 10 zorunlu anahtarının yanına opsiyonel olarak taşır
   (`cross_m` gibi; test_flight_wiring projeksiyonu güncellendi).
3. **Takımı yukarı kilitli göbek inişinde flare servosu atlanır:** `flap_gear`
   tam arızasında (kol yukarı donmuş) uçak 45 ft kapısına 250–310 kt ile gelir;
   gear-down (~220 kt) için ayarlı baseline 45 ft flare yasası aynı pitch
   çekişini (V/V_ref)² büyütüp uçağı 45 ft üstüne fırlatıyor ve kapı
   kapanınca 45 ft çevresinde limit-cycle → `no_touchdown_float` üretiyordu
   (kalkış düzeltilince `gear_state` artık 0.0 olduğundan `flap_gear` jam'i
   gerçekten yukarıda donuyor; taban bu senaryolarda hatalı biçimde aşağıda
   donuyordu). Bu konfigürasyonda `flare_active` açılmaz; twin'in faz-5
   `gear_up` yasası uçağı 0.3–1.1 m/s batışla temasa indirir. Normal iniş
   (`gear_stuck_up=False`) davranışı bayt-bayt eskisidir.

Gerçek uçuş A/B (5 işçi, `real` mod, aynı 90 senaryo, W7 öncesi/sonrası):

| Set | Önce | Sonra |
|---|---|---|
| Temiz demo 4'lüsü | 4/4 full, max G 4.443/4.028 | 4/4 full, max G 1.748/1.926; batış 0.449/0.331 m/s |
| Geniş sonda 18 (m=1.0, none/engine) | 16/18 full, 18/18 >3 g, max 5.278 | 16/18 full, 0/18 >3 g, max 2.412 |
| W7 90 | 74 full / 12 partial / 4 fail; 54 >3 g, p99 5.278, ort 3.421 | 80 full / 6 partial / 4 fail (crash 2, HL 2); 14 >3 g, p99 4.051 (tavan indeks), max 4.051, ort 2.294 |

Kalan >3 g kaynakları (dürüst): 13/14 `sensor_noise` senaryosu (gürültünün
sonlu-fark rate tahmini → elevator/pitch döngüsüne taştığı yük; alternatif
süzgeçler temiz uçuşta limit-cycle üretti) + 1 `cg_shift` hard_landing.
Hard_landing sayısı tabanla aynı (2), crash aynı (2), tailstrike 0.

## İkiz Modları (A5 gerçek `PX4Twin.step` bağlantısı)

`PX4Twin.step(state, dt) → dict[kanal_adı → float]` dönüş sözleşmesi
kilidlidir: yalnızca 6 sürülebilir `fcs/*-cmd-norm` kanalı, değerler
`[−1, 1]` (throttle `[0, 1]`). `run_flight(..., use_twin_commands=...)`
bu dönüşü tüketip tüketmemeyi seçer; **Gen-0 v1 taban çizgisi varsayılanda
birebir korunur**:

| Mod | Bayrak | İkiz çağrımı | Dönüş |
|---|---|---|---|
| `fallback` | `use_twin_commands=False` (varsayılan) | 100 Hz prob (`twin_acc` biriktirici) | **yok sayılır** — komutları Gen-0 taban üretir (v1 davranışı) |
| `real` | `use_twin_commands=True` | her fizik adımında (120 Hz) | **tüketilir** — döndürülen her kanal `_write` ile fdm'e yazılır |

`real` modunun kuralları:

- Döndürülen her kanal `_write` ile yazılır: sürülemez kanal adı
  **Türkçe mesajlı `KeyError`**, sonlu olmayan (`nan`/`inf`) değer
  `ValueError` üretir — sessiz maskeleme yoktur. Sıkıştırma rolden
  okunur (throttle `[0,1]`, diğerleri `[−1,1]`).
- Boş/`None` dönüş o adımda taban otopilotla geçer (**hibrit**).
- `NotImplementedError` → `twin_stub=True`, `ValueError` →
  `twin_fault=True`: ikiz **kalıcı kilide** alınır, kalan uçuş taban
  otopilotla sürer (gece koşusu asla çökmez).
- Motor çalıştırma (`set-running`), iniş takımı (`gear-cmd-norm`) ve fren
  (`fcs/brake-cmd`) harita dışı ev sahipliği işleridir; her iki modda
  taban otopilot yazar, `real` modda ikiz 6 fcs kanalının ÜZERİNE yazar.

**Kayıt (`twin_mode`):** `flight_summary` sözleşmesi donduğu için özetiNE
ekstra alan YAZILMAZ. Mod şu kanallarla kanıtlanır: CLI çıktısındaki
`ikiz modu: real|fallback` satırı, koşum kaydının `twin_mode`/`twin_stub`/
`twin_fault` alanları (API dönüşü) ve `--telemetry` CSV'sinin son
satırındaki meta kaydı: `# meta twin_mode=real twin_stub=False
twin_fault=False data_rows=76000`.

### Karşılaştırmalı koşum (seed=42, 3 senaryo, 2026-12-17)

| Senaryo | `fallback` (v1, Gen-0) | `real` (PX4Twin komutları) |
|---|---|---|
| `m42-000000` | `failure` · G 2,47 · sapma 2,1 m | `failure` (hard_landing + runway_exit) · G 1,47 · sapma 301,9 m |
| `m42-000001` | `full_success` · G 2,50 · sapma 4,2 m | `failure` (hard_landing + runway_exit) · G 1,47 · sapma 246,4 m |
| `m42-000002` | `failure` (hard_landing) · G 2,77 · sapma 17,3 m | `failure` (hard_landing + runway_exit) · G 2,27 · sapma 3.292,2 m |

- **fallback determinizmi:** yeni koşumun `flight_summary` JSON'ları v1
  artefaktlarıyla bayt-bayt özdeş (`diff` → 3/3 IDENTICAL).
- **real stabilite:** 3/3 uçuş uçtan uca tamamlanır (temas ✓, kaza ✗,
  NaN ✗; `twin_stub=False`, `twin_fault=False` — gerçek yasa hiç kilit
  tetiklemedi). Sonuç değişimi **normal ve değerlidir**: ikiz yumuşak
  pitch/itki hattıyla G'yi 2,5 → 1,5 bandına çeker ama yatay tutuşu
  zayıftır — merkezi hat 246-3.292 m açılır ve üçü de pistten çıkar.
  Evrim hattının ilk gerçek iyileştirme hedefi netleşir: yatay kanal.

## Seyir Sıkıştırma (plan.md §10 revize notu — sim-süre kısaltma kolu)

`run_flight(..., cruise_speedup=1.0)` / CLI `--cruise-speedup`: SEYIR
fazında (ve yalnızca orada) fizik adımı `DT × speedup`'a büyütülür
(`fdm.set_dt`), fazdan çıkışta taban dt'ye dönülür; faz sınırına kalan
süre kadar kısmi adımla **tam** inilir (yumuşak geçiş — ortalama adımdan
daha doğru). Kalkış/tırmanış/alçalma/yaklaşma/iniş adımları ASLA
değişmez. Otopilotun süre-bağımlı bileşenleri (alçak geçiren `tau`,
enine-iz türevi, pitch slew oranı) `dt/DT` oranıyla ölçeklenir — kontrol
döngüsünün fiziksel oranları sıkıştırılmış faz içinde de korunur.
`speedup=1.0` iken `fdm.set_dt` hiç çağrılmaz: taban çizgisi
bayt-bayt korunur (regresyon: 3/3 `flight_summary` JSON'u ÖZDEŞ).

**Politika: Tier-1 hız, Tier-2 doğruluk.** Seyir, görevin %39,5'idir
(300/760 sn) ama kritik olay yoğunluğu düşüktür; sıkıştırmanın uyarlama
(metrik kayması) etkisi Tier-2 gerçek PX4 SITL doğrulamasında silinir
(plan.md §10 revize notu, 18 Aralık gece kararı — bütçe kolu (a)).

### Ölçüm tablosu (seed=42, 3 senaryo, fallback, 2026-12-17)

| speedup | outcome (3 senaryo) | max G | sapma | batış | SEYIR kapısı (alt_dev) | duvar/uçuş | kazanç |
|---|---|---|---|---|---|---|---|
| 1 (taban) | failure / full_success / failure | 2,47 / 2,50 / 2,77 | 2,1 / 4,2 / 17,3 m | 3,23 / 0,85 / 4,38 m/s | 162 / 162 / 180 ft | 10,2 sn | — |
| 2 | **aynı** | 2,47 / 2,50 / 2,67 | 2,1 / 4,2 / 17,4 m | 3,20 / 0,86 / 3,57 m/s | 164 / 164 / 179 ft | 8,6 sn | %15 |
| 4 | **aynı** | 2,47 / 2,50 / 2,69 | 2,1 / 4,1 / 17,5 m | 3,24 / 0,90 / 3,07 m/s | 182 / 182 / 196 ft | 7,2 sn | **%29** |
| 8 | **BOZULUR** (sc2 → full_success flip) | **4,8 / 5,5 / 5,1** | 1,8 / 4,0 / 20,4 m | 3,12 / 1,02 / 0,97 m/s | 79 / 84 / 102 ft | 7,6 sn | %25 (plato) |

Okuma:

- **speedup=2 ve 4 kararlı:** outcome'lar birebir korunur; sakin hava
  senaryolarında (sc0, sc1) max G/sapma değişMEZ. sc2'deki kayma
  (max_g 2,77→2,69, batış 4,38→3,07) dt fiziğinden değil,
  **sensor_noise RNG akışının yeniden hizalanmasından** gelir (sıkışma
  seyir adım sayısını düşürünce gürültü çizimi sırası kayar) — gürültüsüz
  senaryoların değişmezliği bunu kanıtlar.
- **SEYIR kapısı (alt_dev < 200 ft) izlemede:** 4×'te 182-196 ft'e
  tırmanır ama sınırı hâlâ aşmaz; 8×'te metrik yön değiştirir ve G
  3.0'ı aşar (15 Hz etkin karar hızı pitch döngüsünü osile ettirir) —
  **8× reddedildi** (fizik bütünlüğü ihlali).
- **Kazanç tavanı:** teorik adım azalması 4×'te %29,6 (seyir 36.000
  adım → 9.000); ölçüm bunu doğrular. 8× ek kazanım vermez — kalan
  maliyet sıkıştırılamayan 61.200 adım + model yükleme sabitidir.
- **Önerilen Tier-1 varsayılanı: `cruise_speedup=4.0`** (gece koşuları
  için `--cruise-speedup 4`). Kod varsayılanı **1.0** kalır: yayımlanmış
  taban çizgileri bayt-determinizmli kalsın; 4× orkestratör/gece
  yapılandırmasında açıkça seçilir.

```bash
python -m runner_jsbsim.runner --smoke-gen --cruise-speedup 4   # önerilen gece ayarı
```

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

## Ölçekleme Profili (plan.md §10 kalibrasyonu)

`smoke.py`'ın ölçtüğü `per_step_ms` TEK koşumlu bir fizik alt sınırıdır;
havuz ölçeğinde paralelleştirmenin gerçek getirisi ancak gerçek
`Tier1Runner` koşumlarıyla görülür. `profile.py` her (senaryo × işçi)
kombinasyonunu GERÇEK koşar (duvar süresi, uçuş/sn, işçi başına verim),
bütçeye sığmayan kombinasyonları granüler projeksiyonla kırpar
(`executed=false` satırlar nedeniyle raporlanır — sessiz kırpma yoktur)
ve `extrapolate` ile 1M senaryoluk nesil süresini hesaplar. Koşum
`fallback` (Gen-0 v1 tabanı) modunda ve telemetrisizdir; `seed=42`
deterministiktir (sonuç dağılımı sabittir, duvar süresi OS'e bağlıdır).

```bash
python -m runner_jsbsim.profile                       # varsayılan: counts=10,30 × workers=1,3,5,10
python -m runner_jsbsim.profile --budget-s 120        # sıkı bütçe: pahalı kombinasyonlar kırpılır
python -m runner_jsbsim.profile --counts 10 --workers 1,5 --scenarios-per-gen 1000000
```

### Ölçülen eğri (Windows 11, 28 çekirdek, Python 3.14.6, jsbsim 1.3.3 — 2026-12-17)

> **W12.6 notu (profil modeli):** Aşağıdaki ölçüm tablosu W12.4 öncesinde
> `batch_size=512` (her dilim tek havuz görevi) ve eski `_task_count` modeliyle
> alınmıştır; "5 (kapak)" ve "5→10 işçi sıfır getiri" sonuçları o dönemin sabit
> 5 dilim varsayımına aittir ve tarihseldir. W12.6'da `profile.py`
> `_task_count(count, batch_size, workers)` / `_effective_workers` /
> `_projected_wall_s` işçi sayısını `plan_batches(..., workers=workers)`'a
> geçirir (`Tier1Runner.run` ile birebir); `batch_size=4` ile görev sayısı
> işçiyle ölçeklenir (ör. `_task_count(10, 4, 10)=10`, projeksiyon 13,0 sn;
> `_task_count(250, 4, 10)=70`, `(250, 4, 12)=71`). Bu yüzden 1M senaryo
> ekstrapolasyonundaki "5 işçi tavanı" güncel kod için geçerli değildir; yeni
> ölçüm için `python -m runner_jsbsim.profile` yeniden koşulmalıdır.

| Senaryo | İşçi | Efkt. işçi | Duvar (sn) | Uçuş/sn | İşçi başına (uçuş/sn) | Sonuç (tam/yarı/başarısız) |
|---|---|---|---|---|---|---|
| 10 | 1 | 1 | 89,64 | 0,1116 | 0,1116 | 1/1/8 |
| 10 | 3 | 3 | 44,17 | 0,2264 | 0,0755 | 1/1/8 |
| 10 | 5 | 5 | 26,23 | 0,3812 | 0,0762 | 1/1/8 |
| 10 | 10 | 5 (kapak) | 27,92 | 0,3582 | 0,0358 | 1/1/8 |
| 30 | 5 | 5 | 68,54 | **0,4377** | 0,0875 | 2/3/25 |
| 30 | 1 / 3 / 10 | – | koşulmadı | – | – | bütçe kırpma (projeksiyon 268,9 / 110,6 / 56,8 sn) |

Toplam profil ~4,3 dk'da tamamlandı (bütçe 240 sn + %25 tolerans; watchdog
düşmesi 0). "Efkt. işçi" = `min(workers, görev_sayısı)`: havuzun gerçek
paralellik derecesi.

**Bulgular:**

1. **Gerçek uçuş maliyeti 8,96 sn** (seri taban) — smoke sabitinden
   (0,019-0,020 ms/adım × 480 sn görev ≈ 1,15 sn) **~7,8 katı**. Üç
   bileşke: (a) görev 480 değil **760 sn sim** (×1,58), (b) PX4 ikizi
   prob çağrısı + Gen-0 otopilot + uçuş başına model yükleme tepesi
   (fizik üstü ×4,9), (c) havuz/porsiyon verimi ~%78 (spawn + son-dilim
   dengesizliği).
2. **1→3→5 işçi ~doğrusal ölçeklenir**: hızlanma 2,03× / 3,42×
   (getiri +%102,9 / +%93,3) — CPU-bağlı koşum 28 çekirdekte çekirdek
   başına beklenen getiriyi veriyor (aşırı yükleme yok).
3. **5→10 işçi: sıfır getiri (tarihsel ölçüm — eski sabit 5 dilim modeli)**
   (aynı count'ta −%6,0 = gürültü; en-iyi-kademe karşılaştırmasında −%18,2):
   o dönemde `plan_batches` havuzu sabit **5 dilime** bölüyordu (plan.md §2
   karar 24), küçük havuzda görev sayısı 5'i aşamıyordu. W12.6'da `profile`
   modeli `workers` dilim bölmesini kullanır (yukarıdaki W12.6 notu); bu
   madde ve tablo tarihseldir.
4. **Sonuç dağılımı deterministiktir**: count=10 → 1 tam / 1 yarı /
   8 başarısız (tüm işçi değerlerinde birebir aynı); count=30 → 2/3/25.

### 1M ekstrapolasyonu (`extrapolate`, 1.000.000 senaryo/nesil)

| İşçi | Uçuş/sn | 1M nesil süresi | Not |
|---|---|---|---|
| 1 | 0,1116 | 2.490,1 saat | seri taban |
| 3 | 0,2264 | 1.226,9 saat | +%102,9 getiri (1.263 saat kazanım) |
| 5 | 0,4377 | **634,6 saat** | en iyi ölçüm (30 senaryoluk havuz) |
| 10 | 0,3582 | 775,4 saat | ölçüm küçük-havuz kapağı altında; **doğrusal üst sınır 249,0 saat** |

- **Anlamlı işçi sayısı (ölçülen): ~5** — 5→10 getiri, %10 eşiğinin
  altına iner (W12.4 öncesi ölçüm; Amdahl + eski sabit 5 dilim kapağı —
  tarihsel).
- **1M ölçeğinde kapak açılır**: ölçümdeki `batch_size=512` ile 1M senaryo
  ~1.955 görev üretir (W12.4 notu: yeni varsayılan `batch_size=4` ile ~250.000
  görev; 10+ işçi yük dengesi daha da iyidir, ölçülen duvar süreleri bu
  tabloda değişmedi); W12.6'da `plan_batches` `workers` ile bölündüğünden
  sabit 5 dilim kapağı yoktur; 10+ işçi gerçekten devreye girer. 10 işçi
  idealde ~249 saate indirir — ama bu DOĞRUSAL VARSAYIMDIR (ölçülmemiş;
  güncel modelle yeni ölçüm gerekir); bellek bant genişliği doymadan garanti
  edilmez.
- **plan.md §10 karşılaştırması**: hedef 8-14 saat/nesil; ölçülen gerçek
  634,6 saat (5 işçi) — hedefin **~45-79 katı**. Smoke kalibrasyonunun
  "~65 saat fizik taban üst sınır" tahmini gerçek havuz koşumunda
  **~9,7× saptı** (ikiz + otopilot tepesi havuz ölçeğinde de taşınır).
  §10'un dengeleyici kolları (huni hacmi, Tier-1 filtre oranı,
  senaryo-nesil ölçeği) bu ölçümle yeniden kalibre edilmelidir.

JSON raporu `artifacts/profile/profile_<ts>.json` altına yazılır
(`artifacts/` gitignored; plan.md §14.2 koşum-çıktı kökü).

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

---

## W9 düzeltmesi: iniş ek süresi (`LANDING_GRACE_S = 30 sn`)

W9 taban koşusunda `gen_000` (tanım varyantı) 20 senaryonun 14'ünde
`no_touchdown_float` aldı; kök neden adım adım ölçüldü:

- Stok f16 görev sonuna (760 sn) 1 sn kala temas ediyordu: `m43-000000`
  teması **758,92 sn**. Yani 760 sn'lik sabit görev çizelgesi stok uçak için
  bile tavana yapışıktı.
- Varyant tanım aynı senaryoda 760 sn'de **94 ft AGL**, `hdot −12 ft/s`,
  `vc 204 kt`, `theta −1,6°` durumundaydı → ~8 sn sonra güvenle temas
  edecekken görev bitiyordu.
- 3 senaryoluk ayrıştırma (varyant/stok × VC açık/kapalı): varyant 2/3
  partial `no_touchdown_float`, stok 3/3 full; VC bayrağı sonucu
  değiştirmiyor → suçlu kontrol yasası değil, **sabit zaman çizelgesi**.

Düzeltme (`runner_jsbsim/flight.py`):

- `LANDING_GRACE_S = 30.0`, `LANDING_GRACE_MAX_AGL_FT = 500.0`.
- `_landing_grace_active(m, last_s, t)`: `MISSION_END_S ≤ t < MISSION_END_S +
  LANDING_GRACE_S`, son faz (INIS) aktif, go-around / temas / kaza yok, son
  ölçülen durumda `agl ≤ 500 ft` ve `hdot < 0` (alçalma) ise ek süre açık
  kalır; faz 5'te kalınır (`phase_idx` 6'ya ilerlemez), tempo aynıdır.
- `n_steps` üst sınırı ek süre + go-around penceresini kapsar
  (`760 + 30 + 60 = 850 sn`); `t < 760` olan tüm uçuşlar **bayt-bayt aynı**.
- Kısa finâl dışı (`agl > 500 ft`) veya alçalmayan uçak ek süre almaz —
  gerçek "float" hâlâ `no_touchdown_float`'tır.

Ölçüm (`w9_chain` gen_000 20 senaryo, `use_twin_commands=True`):

| Durum | full | partial | failure | temas t aralığı |
|---|---|---|---|---|
| varyant, ek süre öncesi | 6/20 | 14/20 (`no_touchdown_float`) | 0 | 758,3–759,7 sn (10 senaryoda hiç yok) |
| varyant, ek süre sonrası | **15/20** | 4/20 (`no_touchdown_float`) | 1/20 (`hard_landing`) | 756,3–775,8 sn (10 temas 760+ sn) |
| stok f16, ek süre sonrası | 19/20 | 1/20 (`goaround_abort`) | 0 | 745,8–758,9 sn (değişmedi) |

Kalan 4 float (m43-000004/000007/000012/000018) 790 sn'de hâlâ temas
etmeyen (flap_gear/engine/sensor_noise) senaryolardır; bunlar gerçek
float'tır ve evrimin çözeceği işlerdir.
