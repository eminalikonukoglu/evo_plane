# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/) · Sürümleme: [SemVer](https://semver.org/)

## [Unreleased] — W12.12 (2027-01-01, jiroskop + gövdeye özel otopilot; KAPI 4 GEÇTİ: 4/4 şart, yakıt −%18,7; sürüm yok)

Ayrıntı ve ölçümler: `docs/w12_12_duzeltme_raporu.md`. Uçuştaki güvenlik sınırları ve kapı eşikleri değiştirilmedi.

### Added
- Otopilot ölçülen dönme hızlarını kullanır; sensör gürültüsünde iniş bozulmaz. Gürültüsüz uçuş aynı kaldı.
- Her nesilde iki finaliste kendi uçuş yasası aranır ve görülmemiş 100 senaryoda sınanır.

### Changed
- Uçmadan önceki kararlılık elemesi JSBSim uçuş modelinden ölçülür.
- Aday dağılımı CMA 4, arşiv 5, çeşitlilik 1, yönlendirmeli 12; kanat alanı alt sınırı 20 m².

### Fixed
- Uçuşu eksik kalan uçuş yasası kıyaslanamaz: mevcut yasa korunur, eksik arama uçuşu hata listesine yazılır.

## [Unreleased] — W12.11 (2026-12-31, hız payı ve son yaklaşma; KAPI 4 GEÇTİ: 4/4 şart, yakıt −%15,5; sürüm yok)

Ayrıntı ve ölçümler: `docs/w12_11_duzeltme_raporu.md`. Kapı eşikleri ve güvenlik kuralları değiştirilmedi.

### Fixed
- W12.10 kısa denemesinde terfi çıkmadı: 445 kt tırmanış başlangıç gövdesinde hız sapması payının neredeyse
  tamamını harcıyordu. Tırmanış 415 KTAS; hız sapması ilk nesil gövdelerinde +%10-12 → +%4-5.
- Son yaklaşma 1100 yerine 950 ft altında sığlaşır.

### Changed
- Uçuş yasası evrimi: hız payı +%6 → +%4, `p5_flat_agl_hi_ft` aranan ayarlara eklendi (16 ayar).

## [Unreleased] — W12.10 (2026-12-30, tutumlu tırmanış + hızlı alçalma + yumuşak temas; KAPI 4 W12.9 koduyla KALDI: 3/4 şart; sürüm yok)

Ayrıntı ve ölçümler: `docs/w12_10_duzeltme_raporu.md`. Kapı eşikleri değiştirilmedi.

### Changed
- **Evrilen otopilotların başlangıcı:** alçalma hız tavanı 300 → 350 kt, tırmanış 250 KCAS / 445 KTAS, temas
  batışı 2,0 → 1,6 ft/s. İki şampiyonda 500/500 tam başarı; eski otopilota göre yakıt −%0,6 → −%2,1/−%2,3.
  Varsayılan otopilot (KAPI 4 kıyas tabanı) değişmedi.
- Sentez tırmanış yasasını 10 uçuşluk havuzda hız sapmasına göre elemez (60 → 30 uçuş).
- Uçuş yasası evrimi: tırmanış ayarları eklendi, arama şampiyon gövdede, hız sınırı başlangıç uçağına göre.

### Fixed
- Kalkışta yer algılama tekerlek temasını da kullanır; sabit 5,6 ft eşiği yüzünden evrilen gövdelerin çoğu
  pistte "havada" sayılıyor, hafif olanların bir kısmı hiç kalkmıyordu.

## [Unreleased] — W12.9 (2026-12-30, motor geni + iniş evrimi; sürüm yok)

Ayrıntı ve ölçümler: `docs/w12_9_duzeltme_raporu.md`. Kapı eşikleri değiştirilmedi.

### Added
- **Motor itkisi geni** (`engine_thrust_n`, motor başına 45–90 kN): genom 11 boyut; motor kütlesi ve
  kısmi güç verimi gövde tahminine girer.
- **Motor arızası palyesi** (`eo_flare_sink_fps`, `eo_flare_sched_agl_ft`, `eo_flare_sched_agl_lo_ft`;
  0 = kapalı): yalnız `engine_out` bayrağı etkinken. 50 zor arızalı uçuşta 46 → 50 tam başarı.
- **İniş yasası evrimi** (`orchestrator/landing_evolution.py`): 13 ayar, nesil başına 8 aday,
  görülmemiş senaryolarda doğrulama.

### Changed
- W12 durum dosyalarının CMA boyutu değişti; W12.8 ve önceki koşular `--resume` ile sürdürülemez.

## [Unreleased] — W12.8 (2026-12-30, KAPI 1 onarımı + yakıt; sürüm yok)

Ayrıntı ve ölçümler: `docs/w12_8_duzeltme_raporu.md`. Kapı eşikleri değiştirilmedi.

### Changed
- **Varsayılan otopilot** artık W12.7 sentezinin başlangıç noktasıdır (`DEFAULT_AUTOPILOT_DEF`);
  eski tanım `LEGACY_AUTOPILOT_DEF` adıyla korunur. KAPI 1 tabanı 35/40 → **40/40**. Bu, KAPI 4
  kıyas tabanını da güçlendirir (yaklaşık %0,7 daha az yakıt).
- **Finalist seçimi:** güvenlik eşitliğinde önce ön eleme yakıtı, sonra objective ve indeks.
  Ortak otopilot yüzünden objective bütün adaylarda aynıydı; seçim fiilen indeks sırasıydı.

### Added
- **Tırmanış yasası** (`takeoff_vc_cap_kt`, `takeoff_vc_cap_band_kt`, `climb_speed_kt`; 0 = kapalı):
  sentez her gövdede 4 adayı tam görevde uçurur (20 → 60 çağrı). Havuz hız sapması +%1'i aşan aday
  seçilmez.
- **AeroSandbox yönlendirmesi:** nesil başına 6 ek aday; ön eleme geçmişinden öğrenilen güvenlik
  modeli iniş riski yüksek gövdeleri geri plana atar.
- **Başlangıç uçağı çapası:** terfi eden aday başlangıç uçağına karşı da 250 uçuşta güvenlik
  vetosu almamalıdır.

## [Unreleased] — W12.7 (2026-12-29, KAPI 3 güvenlik onarımı; KAPI 3 seed 47 GEÇTİ: 13/20 = %65; KAPI 4 KALDI — son denetim 9002, üçüncü kez; sürüm yok)

> **Durum / kapsam:** KAPI 3 seed 47 (w12-v2) `artifacts\w12_gate3_seed47_w127\w12_report.json`
> — **GEÇTİ: güvenlik 13/20 = %65 ≥ %50** (önceki w126 1/20 = %5 KALDI; aynı tohum, aynı
> eşikler). D4 1. evrim `artifacts\w12_gate4_w127_s43` ve 2. evrim `artifacts\w12_gate4_w127_s44`
> **tamamlandı** (20/20 nesil, 0 hata; 8720 ve 12 728 uçuş; güvenlik %92,5 / %80,0; 81 gövde;
> şampiyonlar `g001-c01` ve `g013-c08`); **son denetim 9002 (üçüncü kez; 9000/9001 geçersiz)
> koşuldu: KAPI 4 KALDI — `gate4_passed=false`** (`artifacts\w12_gate4_w127_s43\w12_acceptance.json`):
> güvenlik vetosu `inis_g_ihlali` (p90 3,044 G > 3,0) + performans `fuel_rel_delta=-0.0131`
> (gereken ≤ −0,05); birlikte tasarım ve tekrarlanabilirlik GEÇTİ. Eşikler değiştirilmedi;
> **sürüm 0.20.0 yok**, README iddia düzeltmeleri ve `main` birleştirmesi yok; 9002 havuzu
> yeniden kullanılmaz (yeni koşu ancak yeni bir plan kararıyla). Ayrıntı:
> `docs/w12_7_duzeltme_raporu.md`.

### Fixed
- **A3 — codesign Opti drifti ve kamber (`airframe/codesign.py`):** `camber` artık Opti değişkeni
  değil (hedef (gen) değerinde sabit; `_OPT_SHAPE_VARS` 7, `_FD_ABS` kamber yok); güven bölgesi
  yarıya indirildi — `_TRUST_REL` b/S ±%1 (`wingspan_m`: 0.01, `wing_area_m2`: 0.01), `_TRUST_ABS`
  taper 0.015, `tip_twist_deg` 0.25, `sweep_deg` 0.5, `tail_volume_ratio` 0.025, `cg_fraction`
  0.005, `thickness` 0.0025. Gerekçe: doğrusal yakıt vekili her değişkeni güven bölgesi sınırına
  itiyordu; hiç mutasyon yokken (`genes=taban`) bile P0 gövdesi 17/20 güvensizdi (`camber +0,005`
  tek başına tabanı bozuyordu). Yeni kodla P0 **20/20 güvenli**, yakıt 3,8813 kg/nm (−%0,66 vs
  taban 3,9071). Geriye dönük: w126 20 finalisti yeni codesign gövdeleriyle **1/20 → 6/20 (%30)**.
- **A2 — göbek inişi (gear-up) flare'ı ve ağır/tek motorlu inişler (`px4_twin/controller.py`,
  `px4_twin/synthesis.py`):** iki opt-in EG anahtarı (varsayılan 0 = eski davranış bayt-eşit):
  `gear_up_flare_td_sink_fps`, `flare_thr_sink_kp`; `_EG_DEFAULTS` 41 → **43**. Göbek inişi
  flare yasası: latch anında theta_s trim referansı dondurma (`_flare_theta_ff`), hedef temas
  batışı `gear_up_flare_td_sink_fps`, hold-off kapalı, flare gaz desteği
  `flare_thr_sink_kp · max(0, err − 0,5)` yalnız AGL ≤ `flare_sched_agl_ft`, gear flare'da
  speedbrake = 1.0. Sentez: `_EG_START["p3_theta_min_rad"]` −0,05 → **−0,20**;
  `_EG_FIXED_START = {"gear_up_flare_td_sink_fps": 1.5, "flare_thr_sink_kp": 0.075}` (başlangıç EG
  26 anahtar); `_ROBUST_LOOP_ID = "rate_pi+flare_hddot"`; `_PARAM_SEARCH_ENABLED = False`
  (koordinat inişi + LQR seçimi kapalı; yapı araması `[base, rate_pi+flare_hddot]`, 20 çağrı +
  stage2 10 LQR çağrısı `selected=False`); sentez ~66 s/tohum.

### Changed
- **KAPI 2 / 5 tohum (2×76000 taban, gerçek arızalar, w12-v2, 44+145):** 5 tohum (1040–1044)
  **40/40 × 5** (önceki W12.6: 40/39/39/40/40); resmî rota yakıtı DEFAULT'a göre **−%0,7191 × 5**
  (DEFAULT 35/40, 3,71809 kg/nm, |td| 53,63 kt, G p90 3,070; AP'ler |td| 9,34 kt, G iniş p90
  2,367). w126 finalist 20 gövde: eski codesign gövdeleri **13/20**, yeni codesign gövdeleri
  **10/20** güvenli. `px4_twin.verification` 29/29 PASS; `ruff check px4_twin` temiz.
- **A4 — test pinleri (`6bf2694`):** `_EG_DEFAULTS` 43, `energy_guidance` 44 anahtar, `_EG_START`
  p3 −0,20, `stage1` davranış pinleri (`loop_search.candidates=[base, rate_pi+flare_hddot]`,
  `accepted_moves=[]`, `flight_calls=20` + stage2 10 LQR `selected=False`), codesign trust/kamber
  sim regresyonu (`test_sim_w127_design_deltas_exclude_camber_and_fit_trust_region`); **tam paket
  2183 passed (801,89 s)**; `ruff check .` temiz.

### Added
- `docs/w12_7_duzeltme_raporu.md` (kök neden, A3/A2/A4 değişiklikleri, w126→w127 KAPI 3 ve 5
  tohum KAPI 2 tabloları, dürüst riskler, D4/9002 nihai sonucu); W12.6 raporu/CHANGELOG'una W12.7
  kapsam notu, `docs/w12_d4_raporu.md` §7'ye W12.7 durumu, `airframe/README.md` `codesign.py`
  satırı, `docs/w12_d2_raporu.md` başlığına W12.7 notu. **Kök `README.md` değiştirilmedi.**

### Verification (W12.7)
- **KAPI 3 (seed 47, w12-v2, `artifacts\w12_gate3_seed47_w127\w12_report.json`):** `completed=5`,
  `failed=0`, `errors=[]`, `flights_total=4256` (`base 500, fair_incumbent 400, attribution 100,
  prescreen 756, confirm 2500`), `distinct_airframes_flown=21`, **`safety_pass_rate=0.65`
  (13/20 ≥ %50)**, `elapsed_s=3129.85`, `stopped_reason="completed"`; terfi: gen 1 `g001-c01`,
  gen 2 `g002-c04` → şampiyon **`g002-c04`** (`empty_kg=6253,64`, fp `66ee016eb045…`,
  `autopilot_method="structured"`); gen 0 `g000-c04` held (promising), gen 3 `g003-c10` held
  (promising), gen 4 held (promising yok); nesil süreleri 495,1 / 523,7 / 566,2 / 1072,5 /
  471,9 s. (w126 aynı tohum: 5/5 nesil, 0 hata, 2328 uçuş, 21 gövde, güvenlik 1/20 = %5 → KALDI;
  aynı eşikler.)
- **Tam paket (A4):** **2183 passed in 801,89 s**; `ruff check .` temiz; `px4_twin.verification`
  29/29 PASS; 5 tohum sentez + kapı + yakıt doğrulaması (~66 s/tohum).

### D4 / KAPI 4 (W12.7 — 9002) — KALDI (`gate4_passed=false`)

- **D4 1. evrim (`artifacts\w12_gate4_w127_s43\w12_report.json`):** 20/20 nesil, `errors=[]`,
  **8720/8720 uçuş** (`base 2000, fair 1600, atıf 400, ön eleme 3720, onay 1000`), güvenlik
  **74/80 = %92,5**, 81 gövde, 12 960,57 s. Şampiyon **`g001-c01`** (gen 1; empty 6230,83 kg;
  fp `714898b2ee14…`); tek terfi gen 1 (confirm seed 5015, `fuel_rel_delta=-0.00917`,
  CI [−0.04424, −0.02826], n=250); gen 18 `g018-c09` promising → held.
- **D4 2. evrim (`artifacts\w12_gate4_w127_s44\w12_report.json`):** 20/20 nesil, `errors=[]`,
  **12 728/12 728 uçuş** (`base 2000, fair 1600, atıf 400, ön eleme 3228, onay 5500`), güvenlik
  **64/80 = %80,0**, 81 gövde, 16 014,87 s. Şampiyon **`g013-c08`** (gen 13; empty 6349,19 kg;
  fp `a45960301d0d…`); terfiler gen 9 `g009-c00` (confirm 5137, −%0,973) ve gen 13 `g013-c08`
  (confirm 5197, −%2,197).
- **Son denetim 9002 — üçüncü kez koşuldu (9000, 9001, 9002):**
  `artifacts\w12_gate4_w127_s43\w12_acceptance.json` (`schema="w12_acceptance/1"`, seed 9002,
  count 100, workers 24, `score_version="w12-v2"`, `generated_at=2026-12-29T19:09:21+00:00`,
  `out_root="artifacts\w12_gate4_w127_s43\acceptance"`): **`gate4_passed=false` — KAPI 4
  KALDI.** 9000 (2026-12-25) hatalı/terfisiz D4, 9001 (2026-12-28) w12-v1 + A1 öncesi + tek motor
  içindi; ikisi de geçersizdir, 9002 taze tohumdur.
- **`failures` (aynen iki satır):**
  - `güvenlik: şampiyon tabana karşı veto aldı: inis_g_ihlali`
  - `performans: mil başına yakıt düşüşü yetersiz: fuel_rel_delta=-0.0131 (gereken ≤ -0.05; en az %5 düşük)`

  | Config (100 uçuş) | full | partial | failure | full_rate | Kaza | HL | G p90 | \|td\| med. kt | Yakıt med. kg/nm |
  |---|---|---|---|---|---|---|---|---|---|
  | baseline (2×76000 taban + DEFAULT AP) | 87 | 10 | 3 | 0.87 | 0 | 3 | 3.3317 | 55.695 | 3.8755 |
  | champion (`g001-c01`) | 98 | 0 | 2 | 0.98 | 0 | 2 | 3.044 | 8.93 | 3.8279 |
  | champion_airframe_only | 87 | 11 | 2 | 0.87 | 0 | 2 | 3.0777 | 58.12 | 3.8636 |
  | second_champion (`g013-c08`) | 100 | 0 | 0 | 1.00 | 0 | 0 | 2.5786 | 11.69 | 3.7579 |

- **Kriterler:** **Güvenlik KALDI** — `full_rate_ok=true` (98/100 = 0.98 ≥ 0.97; baseline
  87/100 = 0.87; infra 0) ama
  `evaluate_safety(champion, baseline)` veto `inis_g_ihlali`: aday p90 **3.044 G > 3.0** mutlak
  eşik (incumbent p90 3.3317, `relative_above=false`); diğer kontroller ok (kaza 0 vs 0, HL 2 vs 3
  delta −1, temas hızı 8.93 vs 55.695 kt, temas 100/100 vs 90/100). **Performans KALDI** —
  `fuel_rel_delta=-0.01314` (gereken ≤ −0.05; −%1,31 vs −%5), `fuel_ci95=[-0.05688, -0.04373]`
  (`ci_ok=true`), `fuel_delta_kg_per_nm=-0.05027`, `n_pairs=100`, `n_fuel_pairs=85`, medyan
  **3.8279 vs 3.8755 kg/nm**, `decision="held"` (güvenlik vetosu). **Birlikte tasarım GEÇTİ** —
  şampiyon vs `champion_airframe_only`: medyan 3.82791 vs 3.86361
  (`fuel_rel_delta_vs_airframe_only=-0.005258`, CI [−0.02256, −0.01735]), full_rate 0.98 vs 0.87,
  kaza 0=0, HL 2=2 → `ok=true`. **Tekrarlanabilirlik GEÇTİ** — `g013-c08` vs baseline:
  `fuel_rel_delta=-0.03604`, CI [−0.14222, −0.13364] < 0, `fuel_delta_kg_per_nm=-0.13791`,
  medyan 3.7579 vs 3.8755, full_rate 1.00 (100/100), `safety_ok=true` (vetoes []), `ok=true`,
  `decision="need_more"` (n=100<250). **KAPI 4 kapısı: KALDI (`gate4_passed=false`).**
- **Plan kuralı:** "Şart tutmazsa rapor bunu açıkça yazar, eşik sonradan gevşetilmez" → eşikler
  değiştirilmedi; **sürüm 0.20.0 yok, `main` birleştirmesi yok, kök README iddia düzeltmeleri
  yok**; 9002 havuzu yeniden kullanılmaz (yeni koşu ancak yeni bir plan kararıyla).

## [Unreleased] — W12.6 (2026-12-28, gerçek arıza fiziği + iki motorlu taban + yakıt-duyarlı sentez + kritik altyapı düzeltmeleri)

> **W12.7 kapsam notu:** Bu bölümdeki KAPI 3 seed 47 (w126) "KALDI — güvenlik 1/20 = %5,0" kaydı
> tarihseldir; W12.7 düzeltmeleriyle aynı tohum ve aynı eşiklerle `artifacts\w12_gate3_seed47_w127`
> koşusu **GEÇTİ: 13/20 = %65** (bkz. W12.7 bölümü ve `docs/w12_7_duzeltme_raporu.md`).

> **Durum / kapsam:** **W12.6 doğrulama koşuları: KAPI 3 seed 47 KALDI (güvenlik 1/20 = %5,0 <
> %50), KAPI 1 tazelemesi DEFAULT AP ile 35/40 (KALDI) → D4/9002 başlatılmadı; KAPI 4 yeniden
> koşulmadı.** W12.4 bölümündeki D4 r2 + 9001 kaydı ("geçerli KAPI 4 — KALDI") w12-v1 çağında,
> A1 arıza fiziği düzeltmesi ve W12.5 `w12-v2` öncesi, tek motorlu tabanla üretildiğinden
> **W12.6'da geçersizdir**; HEAD'in kabul aracı `score_version="w12-v1"` köklerini reddeder
> (`AcceptanceError`, CLI çıkış 2). A1 sonrası KAPI 1/2/3, ara kapı, D4 ve D4 r2/9000/9001
> sonuçlarının tamamı geçersizdir. Yeni koşular `artifacts\w12_*_w126*` altındadır (§ Doğrulama
> koşuları). Eşikler değişmedi (KAPI 4: performans ≤ −%5 + GA üst < 0, güvenlik %97/100, birlikte
> tasarım, tekrarlanabilirlik; KAPI 3 %50; ara kapı 38/40); sürüm 0.20.0, README düzeltmeleri ve
> `main` birleştirmesi yok. Ayrıntı: `docs/w12_6_duzeltme_raporu.md`.

### Fixed
- **A1 — twin modda motor ve CG arızaları artık gerçekten uygulanıyor (`runner_jsbsim/flight.py`):**
  `_apply_twin_commands` ham ikiz komutlarıyla `thr_cap`/`thr_limit` (tek motor) ve `cg_shift`
  elevator bias'ını eziyordu; `engine` ve `cg_shift` senaryoları ikiz modda arızasız uçuşla
  birebir aynıydı. Düzeltme: `_BaselineAutopilot._twin_failure_overlay(channel, value)`
  `_apply_twin_commands` (fast-path + yavaş yol), flare gaz devri ve doygunluk ölçümüne
  uygulanır; arıza yokken değer değişmez. **Kanıt:** `m1500-000001` (`engine`, approach, 1.0)
  seed 1040 AP ile twin modda **`full_success` → `failure` (`hard_landing`)** (`max_g_land`
  1,6432 → 3,2923, `td_speed_error_kt` 2,17 → −13,19); 44+145 DEFAULT AP **34/40 → 27/40**,
  eski seed 1040 AP **39/40 → 33/40**; arızasız/klon/`flap_gear`/`sensor_noise` ve legacy
  (non-twin) sonuçlar tam sözlük **bayt-eşit**. Kalıcı regresyon:
  `tests/test_w12_6_failures.py` (sim) + `tests/test_flight_wiring.py`. **Tüm eski kapı
  sonuçları (KAPI 1/2/3, ara kapı, D4, D4 r2/9000/9001) bu düzeltmeyle geçersizdir.**
- **İki motorlu taban (`airframe/definition.py`, A3 ek2 — `d067678`):** tek motorlu
  1×129000 N fallback terk edildi; `default_aircraft_definition()` artık
  `AircraftDefinition.example()` ile **birebir 2×76000 N = 152 kN** (plan hedefi "Hedef iki
  motor"). Gerekçe: gerçek arıza fiziğiyle 44/145 havuzunda 6 `engine` takeoff/climb düşük
  kalıntı itki senaryosu ve 100'lük denetimlerde 4–9 düşük irtifa `engine` senaryosu tek
  motorda KAPI 4 güvenlik şartı %97/100'ü fiziksel olarak imkânsız kılıyordu. 2×76000 ile ilk
  ölçüm (44+145, gerçek arızalarla): DEFAULT **35/40** (engine 1, cg 3), eski seed 1040 AP
  **36/40** (engine 4, cg 0). Taban parmak izi **`cb3cd636aed54b5f…`**; statik itki
  **151 978,55 N / 152 000 N = 0,999859**, simetri **0**; `DEFAULT_ENGINE_COUNT_OVERRIDE=None`
  (2 motor; `1` yalnız deney), `example()` ve `F16_GEN0_SOURCE` (1×129000 ankoru) değişmedi;
  `example` = `example_two_engine` birebir aynı.
- **A3 — kritik altyapı ve admin parity (`9e73240`):** `engine/worker.py::_PersistentPoolRunner`
  düşen dilimler/eksik özetler artık `summarize(..., infra_failure=True, infra_error=…)` yazar
  (`_is_infra_failure` açık bayrağı tanır; `test_engine_worker.py` +32); `pyproject.toml`
  `dependencies = ["numpy>=1.26,<3"]`; CI `timeout-minutes: 60`, `actions/setup-node@v4` (node
  20), `actions/upload-artifact@v4` (`if: always()`, `gate_*.json`), pre-commit `ruff v0.17.7`;
  `runner_jsbsim/profile.py` `_task_count(count, batch_size, workers)` / `_effective_workers` /
  `_projected_wall_s` işçi bölmesini `plan_batches(..., workers=workers)` ile birebir modeller
  (`_task_count(10,4,10)=10`, projeksiyon 13,0 sn; `(250,4,10)=70`, `(250,4,12)=71`);
  `engine/store.py` (16 sorgu `COALESCE(infra_failure,0)=0`), `admin/evaluation.py`
  (`weighted_metrics`, `breakdown`), `admin/server.py`: **`outcomes`/`weighted`/`max_g`/
  `breakdown` kovaları/`done_summaries` `infra_failure=1` işleri dışarıda bırakır**
  (`metrics.evaluate` ile aynı payda); `infra_failures`, `counts.done` ve `rows` tüm işlerdir;
  `px4_twin/verification.py::_default_def` tek kaynak `DEFAULT_AUTOPILOT_DEF` (29 kazanç);
  `.gitignore` `scratch/`, `.scratch/`, `tmp/`.
- **A4 — test sağlığı:** `aerosandbox` üst düzey importları try/except + `pytest.mark.skipif`
  (`test_w11_aero_model/families/screening`) → sim'siz koleksiyon güvenli (A4 turunda
  **2152 collected**; bu turda A2 testleriyle **2178 collected**); duvar saati süre eşikleri
  gevşetildi; `test_schema_v110` canlı artefakt bağımlılığı kaldırıldı; A1/A3 pin ve
  regresyonları (`test_w12_6_failures.py` yeni, `test_flight_wiring.py` +115, `test_twin_step.py`,
  `test_w12_d1_multimotor.py`, `test_admin_evaluation.py` +84 parity, `test_queue_store.py`,
  `test_admin_server.py`, `test_admin_sql_eval.py`, `test_schema_flight_summary_v130.py` +
  `fuel_route_kg` 1.4.0 testleri, `test_engine_worker.py` infra bayrağı). A2 test pin güncellemeleri
  ve tam paket A4 4. turda koşulacak.

### Added
- **A6 — `scripts/w12_6_ap_validation.py`:** otopilot yakıt/güvenlik **geliştirme** doğrulama
  aracı (KAPI 4 kabul aracı DEĞİL; JSON `is_kapi4_acceptance=false`, `schema="w12_6_ap_validation/1"`):
  5 tohum (1040–1044) sentez (`--reuse-dir` önbellek), ara kapı 44+145 × 20 ≥ 38/40, sabit-rota
  yakıt farkı hedefi ≤ −%2 (`--fuel-max-rel`) ve AP full_rate ≥ DEFAULT; çıkış 0/1/2, Türkçe
  `reasons`.
- **A5 — doküman/sözleşme (`contracts/*`, `docs/*`, docstring'ler):** `contracts/README.md`
  `flight_summary` **1.4.0** bölümü + `fuel_route_kg` satırı (`number ≥ 0 | null`, 80 nm sabit
  rota yakıtı; üretici `runner_jsbsim/flight.py::run_flight` → `runner.py::summarize`; tüketici
  `orchestrator/selection_w12.py::row_fuel_per_nm`, `scripts/w12_acceptance.py`);
  `contracts/schemas/flight_summary.schema.json` yalnız kök `description` metnine 1.4.0 cümlesi
  (yapı/`x-version`/alanlar/donmuş örnekler değişmedi); `docs/w12_d4_raporu.md` W12.5 kapsam
  düzeltmesi (D4 r2 + 9001 artık **geçersiz/tarihsel**: w12-v1 çağı + A1 öncesi + tek motor;
  kabul aracı w12-v1 köklerini reddeder — `AcceptanceError`, çıkış 2; §3/§6 w12-v2, §7 W12.6),
  `docs/w12_4_chunk_watchdog_duzeltmesi.md` giriş Durumu, `docs/w12_3_inceleme_duzeltme_raporu.md:85`
  "koşuluyor" çelişkisi, `w12_2`/`w12_3`/`w12_d1`/`w12_d2`/`w12_d31` başlarına tarihsel W12.6
  notu; iki motorlu taban + admin/infra semantiği için `scripts/baseline_gate.py`,
  `scripts/w12_2_autopilot_gate.py` (fingerprint `cb3cd636aed54b5f…`), `orchestrator/run0.py`,
  `orchestrator/w12_loop.py`, `airframe/xml_export.py`, `runner_jsbsim/flight.py` (yalnız
  docstring/yorum), `airframe/README.md`, `runner_jsbsim/README.md` (motor yaması + profil
  modeli), `scripts/README.md`, `engine/README.md`, `admin/README.md`,
  `docs/w6_queue_admin_report.md`, `plan.md`; yeni `docs/w12_6_duzeltme_raporu.md`. **Kök
  `README.md` değiştirilmedi** (sürüm kapanışı; öneri listesi `docs/w12_d4_raporu.md` §5).

### Changed (A2 — yakıt-duyarlı otopilot sentezi; tamamlandı, `85b66aa`)
- **Tasarım (`px4_twin/synthesis.py`, `px4_twin/controller.py`):** amaç fonksiyonunda
  **`DEFAULT_WEIGHTS["fuel_route_kg"] = 0.10** (sabit-rota yakıtı; ham `fuel_per_nm_kg` ağırlığı
  0.0'da kalır); izleme RMS ağırlıkları `speed_track_rms_kt 0.005`, `alt_track_rms_ft 0.00012`;
  **`ENERGY_PARAMS` 24** (yakıt kaldıraçları önce + `climb_speed_guard_kt`), `_EG_BOUNDS` kaba
  adımlar, **`_EG_START`/`_GAIN_START` yakıt-duyarlı sıcak başlangıç** (`p3_theta_min −0.05`,
  `low_speed_thr_kp 0`, `p4` margin 15/15, `sb_off 200`, `xtk 0.40`; throttle `kp 0.0015`,
  `ki 0.0001`; `fw_throttle_ki` alt sınırı 0.0001); **`FLIGHT_CALL_BUDGET` 360**; havuz uçuş
  işçisi varsayılanı **10** (`min(10, cpu, havuz)`). Arıza-fazı havuz sınıfları:
  `gear_up_landing 9.0`, `engine_severe 5.0`, `engine_climb_severe 6.0`, `engine_takeoff_severe
  5.0`, `engine_climb_takeoff_heavy 4.0`, `engine_degraded_heavy 3.0`, `flap_gear_landing 1.0`
  (`_SOURCE_POOL_SEEDS=1`). `px4_twin/controller.py`: `_EG_DEFAULTS` 37 → **41**
  (`climb_speed_guard_kt 0.0`, `climb_speed_guard_theta_max_rad 0.05`, `ground_rudder_kt 0.0`,
  `xtk_bank_limit_rad 0.20`; eski tanımlar bayt-eşit); **`xtk_bank_limit_rad = 0.40` asimetrik
  itki trimini çözdü** (`m145-000006` 40/40; `w12base+0.40` 40/40; kök neden: tek motor kaybında
  yerde/yaklaşmada yanal dönüş `_XTK_BANK_LIMIT=0.20 rad` ile sınırlı → 12,6 km sapma).
- **Final sonuçlar (2×76000 taban, gerçek arızalar, w12-v2; `synth_v7`, resmî `row_fuel_per_nm`,
  44+145):**

  | Tohum | Kapı (eşik 38/40) | Resmî rota yakıt | Ham rel | Full D→AP | \|td\| med. kt | G iniş p90 | Yapı |
  |---|---|---|---|---|---|---|---|
  | 1040 | **40/40** | **−%0,57** | −%1,13 | 35/40 → 40/40 | 8,25 | 2,699 | `cascade_vs+flare_hddot+speed_accel` |
  | 1041 | **39/40** | **−%0,85** | −%0,93 | 35/40 → 39/40 | 5,15 | 2,754 | `rate_pi+flare_hddot` |
  | 1042 | **39/40** | **−%0,68** | −%0,89 | 35/40 → 39/40 | 2,53 | 2,709 | `rate_pi` |
  | 1043 | **40/40** | **−%0,87** | −%0,88 | 35/40 → 40/40 | 4,28 | 2,738 | `low_alt_guard+flare_hddot` |
  | 1044 | **40/40** | **−%0,68** | −%0,08 | 35/40 → 40/40 | 3,35 | 2,762 | `base` |

  **Ara kapı 5/5 ≥ 38/40** (DEFAULT 35/40); kalan 2 non-full: 1041 `m145-000015` HL 3,074 g
  (sınırda), 1042 `m145-000012` `no_touchdown_float` partial; toplam 5 tohumda 0 crash, 1 HL,
  1 float. **Yakıt 5/5 tohum DEFAULT'ın ALTINDA:** −%0,57, −%0,85, −%0,68, −%0,87, −%0,68; ham
  rel −%1,13…−%0,08; paired medyan (44/145) −%0,09/+%0,03, −%0,35/−%0,22, −%0,39/−%0,16,
  −%0,15/−%0,06, −%0,03/+%0,06; birleşik ortalama −%0,06…−%0,39 (1044'te +%0,04 — sınırda).
  DEFAULT: full 35/40 (%87,5), |td| 53,63 kt, G p90 3,07; AP'ler full 39–40/40, |td| 2,53–8,25 kt,
  G iniş p90 2,70–2,76. Tüm tohumlar `method="structured"`, `flight_calls=340 ≤ 360`, süre
  297–429 s (10 işçi; iki paralel koşuda 359–429 s); determinizm OK; `ruff check px4_twin` temiz;
  `px4_twin.verification` 29/29.
- **`scripts/w12_6_ap_validation.py` gerçek koşu:** koordinatör `--fuel-max-rel -0.02` ile
  `artifacts/w12_6_ap_validation/ap_validation.json` → **KALDI 0/5** (yalnız yakıt hedefi −%2'nin
  üstünde; ara kapı 5/5 geçti); `--fuel-max-rel -0.005` (−%0,5 geliştirme eşiği) ile aynı araç
  **GEÇTİ 5/5** (`%TEMP%\ivmex\w12\d36\a2\validation_v7_m05.json`, 196,6 s). KAPI 4'ün −%5'i ve
  co-design (şampiyon yakıtı < gövde-yalnız DEFAULT AP) ayrıca D4/9002'de ölçülecek; AP'nin
  DEFAULT'a göre negatif olması co-design için gerekli ilk adımdır.
- **Dürüst riskler (A2):** −%2 hedefi tutmadı (fizik gerekçesi: 2 motorlu rölanti 0,175 kg/s +
  rota kredisi 2,48 kg/nm, başabaş ~264 kt; DEFAULT rölantide 340 kt süzülüp ~200 kt'de temas
  ediyor, W12 zarfı 150 kt temas için 15–20 s daha uzun finâl → ~%0,3–0,5 maliyet); paired
  medyan 1044'te +%0,04 / 1040 seed 145'te +%0,03; sıcak başlangıç gövde profiline duyarlı;
  `climb_speed_guard_kt` aranıyor ama açılmadı; kalan 2 non-full. KAPI 4 performans şartı
  (≤ −%5 + GA üst < 0) bu sonuçlarla henüz karşılanmış sayılmaz.
  *(Önceki tur tarihsel: `synth_v3` kapı 39/38/37/35/39, yakıt +%0,34…+%1,30, 1042/1043 göbek
  inişi crash, `m145-000006` goaround — bu final turda çözüldü.)*

### Verification (W12.6 — A2 finali dahil; tam paket A4 4. turda)
- A1: 52 + 53 hedefli hızlı test geçti; `ruff check runner_jsbsim` temiz (A1). A3/A4: hedefli
  testler yeşil, ruff temiz (A3/A4/A6). A2 finali (`85b66aa`): `ruff check px4_twin` temiz;
  `px4_twin.verification` 29/29; determinizm OK; 5 tohum sentez + kapı + yakıt (44+145 × 20)
  297–429 s; `scripts/w12_6_ap_validation.py` −%2 ile 0/5 KALDI, −%0,5 ile 5/5 GEÇTİ (196,6 s).
  A5: `ruff check .` ve sözleşme testleri (bkz. `docs/w12_6_duzeltme_raporu.md`). A2 test pin
  güncellemeleri ve tam paket A4 4. turda.

### A7 — bağımsız denetim özeti (`%TEMP%\ivmex\w12\d36\a7\A7_DENETIM_RAPORU.md`)
- 38 bulgu: **19 D, 3 K, 16 A** (15:30 anlık görüntüsü); kritik 4/4 düzeltildi. Açık kalanlar:
  bağımlılık üst sınırı/lock, action SHA pinleri, `__version__="0.1.0"` sabitleri
  (`snapshots/`, `px4_twin/`, `px4_sitl/`), README LQR/MPC/Tier-2/`aircraft_def` iddiaları
  (sürüm kapanışı), `px4_sitl` test kapsamı, bazı test işaretleri/`slow` etiketi, atıl artifact
  temizliği.

### Doğrulama koşuları (W12.6) — KAPI 3 KALDI; D4 / KAPI 4 başlatılmadı
- **Durum:** A1–A7 tamamlandı (A2 finali `85b66aa`, tam paket `fef5619`). Doğrulama: **KAPI 3
  (seed 47, w12-v2, `artifacts\w12_gate3_seed47_w126`) KALDI — güvenlik geçen finalist 1/20 =
  %5,0 < %50** (5/5 nesil, 0 hata, 2328/2328 uçuş, 21 farklı gövde → diğer satırlar geçti; terfi
  yok; finalist uçuşları 301/400 tam; 99 başarısız: flap_gear@approach 21, none@cruise 15,
  engine@climb 14, sensor_noise@approach 8, …; vetolar: inis_g_ihlali 18, hard_landing_artisi 16,
  temas_hizi_hatasi 9, crash_artisi 5). Tanı: taban gövde için sentezlenen tek AP (A2 sıcak
  başlangıç) dürüst arıza senaryolarında CMA mutasyonlu aday gövdelerde taşınmıyor; d33 AP'leriyle
  karşı-olgu 4/20 = %20, yarım adım aday 13–17/20 tam — hiçbiri güvenli değil. Plan kuralı
  ("bir kapı geçilmeden sonraki dalga başlamaz") gereği **D4 (20 nesil × 2 tohum) ve 9002 son
  denetimi başlatılmadı**; eşikler gevşetilmedi.
- **KAPI 1 tazelemesi (`artifacts\w12_gate1_w126\gate.json`, example 2×76000, DEFAULT AP, 44+145):**
  gate **35/40 (%87,5) < 38 → KALDI** (m44-000003 cg_shift GA, m44-000012 sensor_noise HL 3,5165,
  m145-000003 cg_shift GA, m145-000006 engine GA, m145-000019 cg_shift HL 3,0703); continuity 1
  (≤1), symmetry %0, static-thrust 151 978,55 N / 152 000 = 0,999859 → GEÇTİ; tam paket
  **2182 passed** (788,99 s). Sentezli AP ile "sağlam taban" (KAPI 2) 5/5 tohum: 40/39/39/40/40.
- **KAPI 2 tazelemesi:** 18,6 m kanat sondası (2×76000 + A2 sentez, seed 5): sentezli **17/20**
  (3 float, 0 failure; |td| medyan 2,49 kt) ≥ 15/20; DEFAULT AP 6/20. `w12_6_ap_validation`:
  −%2 hedefiyle 0/5 KALDI, −%0,5 geliştirme eşiğiyle 5/5 GEÇTİ (yakıt −%0,57…−%0,87).
- **D4 2×20 nesil (`artifacts\w12_gate4_w126_s43`, `artifacts\w12_gate4_w126_s44`) ve son denetim
  (taze tohum 9002 — üçüncü kez):** başlatılmadı (KAPI 3 KALDI); eşikler aynen korunuyor.

## [Unreleased] — W12.5 (2026-12-28, sabit rota yakıtı ve koşu sağlamlığı)

> **W12.6 kapsam notu:** W12.4 bölümündeki D4 r2 + 9001 "geçerli KAPI 4 — KALDI" kaydı ve
> W12.5'in bu ölçütle ilişkili değerlendirmeleri W12.6'da geçersizdir (w12-v1 + A1 öncesi +
> tek motor); güncel durum W12.6 bölümündedir.

### Changed
- **Yakıt ölçütü sabit rotaya bağlandı (`score_version` `w12-v1` → `w12-v2`):** görev saatle bittiği
  için verimli gövde daha uzağa süzülüyor, ham kg/nm kazancı olduğundan büyük gösteriyordu. Yeni
  `fuel_route_kg` alanı (flight_summary 1.4.0), temas noktası 80 nm'de olsaydı yanacak yakıttır;
  mesafe farkı uçağın son 60 sn'lik seyir tüketimiyle kapatılır. Uçuş davranışı değişmedi. Doğrulama
  (7 senaryo): seyir 20 sn kısaltılınca ham kg/nm %1, `fuel_route_kg` ≤ %0,1 değişti; iki gövde aynı
  mesafeye uçurulunca fark −%2,9, yeni ölçüt −%3,0, eski ölçüt −%4,1. Eski `w12-v1` koşuları
  `--resume` ile sürdürülemez.
- **Onay havuzunda kopya senaryo yok:** aynı uçuşu veren kayıtların (ör. rüzgârsızken farklı rüzgâr
  yönü) yerine aynı tohumdan yeni Monte Carlo senaryosu konur.

### Added
- `orchestrator/run_guard.py`: klasör kilidi (ikinci koşu reddedilir), durum yazılamazsa açık hatayla
  durma, otopilot ayarı önbelleği (`artifacts/synth_cache`; `W12_SYNTH_CACHE_DIR=off` kapatır; kod
  değişince geçersizdir).
- Takılan uçuş ya da ölen işçi: uçuş taze havuzda bir kez yeniden denenir (`Tier1Runner`, ön eleme,
  otopilot ayarı). Otopilot ayarına uçuş zaman sınırı eklendi (180 sn).
- `OPENBLAS_NUM_THREADS=1` varsayılanı ve boş belleğe göre varsayılan işçi sayısı.

### Known issues
- **Motor arızası ve CG kayması uçuşa işlenmiyor:** ikiz otopilot modunda ikizin komutları, arızanın
  uygulandığı taban komutlarını eziyor; bu senaryolar arızasız uçuşla birebir aynı. Düzeltilmedi
  (güvenlik kapısının anlamını değiştirir). **→ W12.6'da düzeltildi (A1):** bkz. W12.6 bölümü
  (`_twin_failure_overlay`; tüm eski kapı sonuçları geçersiz).

## [Unreleased] — W12.4 (2026-12-26, confirm havuzu chunk watchdog düzeltmesi; D4 yeniden koşusu; **sonuç 2026-12-28: D4 r2 tamam, geçerli KAPI 4 denetimi 9001 → KALDI; güvenlik ✓, tekrarlanabilirlik ✓, performans ✗ (+%1,11 yakıt), birlikte tasarım ✗ (+%3,60 yakıt); sürüm/`main` yok**) 

> **W12.6 kapsam notu:** Bu bölümdeki "geçerli KAPI 4" (D4 r2 + 9001) kaydı **w12-v1 çağında,
> A1 arıza fiziği düzeltmesi ve W12.5 `w12-v2` öncesi, tek motorlu tabanla** üretildiğinden
> W12.6'da **geçersizdir** (kabul aracı `score_version="w12-v1"` köklerini reddeder); tarihsel
> kayıt olarak korunur. Güncel durum için W12.6 bölümüne bakın.

### Fixed
- **A1 — `DEFAULT_BATCH_SIZE: 512 → 4` (`runner_jsbsim/runner.py`):** 2026-12-25 D4 koşularının
  (`artifacts\w12_gate4` seed 43, `artifacts\w12_gate4_seed44` seed 44, `--workers 12`) **0 terfi**
  vermesinin nedeni altyapı hatasıydı: `plan_batches(250, workers=12)` → 11×21 + 19'luk dilimler;
  `chunked(dilim, 512)` her dilimi **tek havuz görevine** düşürüyordu; 21 tam uçuş ~150–250 sn >
  `DEFAULT_TIMEOUT_S=120.0` → `result.get(timeout=120)` gönderim sırasıyla beklendiğinden 0. dilim
  (ilk 21 satır) watchdog'a takılıp `_dropped_summary` ile `infra_failure: true,
  infra_error: null` yazılıyordu; `n_pairs=229 < 250` → `need_more`. `workers=24`'te dilim 10–11
  olduğundan çoğu sığıyordu (KAPI 3 d33 gen1'de 11 satır düşmüş, `n_pairs=239`). Düzeltme:
  `DEFAULT_BATCH_SIZE: int = 4` (yorum + `Tier1Runner` docstring güncel); `DEFAULT_TIMEOUT_S=120.0`
  ve `plan_batches` değişmedi. 21'lik dilim 4+4+4+4+4+1 = 6 göreve bölünür (250 senaryo / 12 işçi
  → 71 görev, en büyük porsiyon 4; porsiyon başına ~26 sn ≤ 120 sn). `engine/worker.py::
  _PersistentPoolRunner` ve `runner_jsbsim/profile.py` `DEFAULT_BATCH_SIZE`'ı import ettiğinden
  otomatik 4'e geçer. `ruff check runner_jsbsim` temiz (A1).
- **Etki — eski D4'te kaç onay havuzu terfi ettiriciydi:** eski `confirmation` kayıtlarına göre
  seed 43'te 15 onaylı nesilden **8'i**, seed 44'te 9'dan **6'sı** `fuel_ci95` tamamen negatif +
  veto yokken yalnız `n_pairs=229` yüzünden `need_more` kalmıştı (ör. seed 43 gen1 `g001-c01`:
  `fuel_rel=-2,69%`, GA `[-0,0956, -0,0916]`, veto yok; seed 44 gen02 `g002-c07`: `fuel_rel=-3,33%`,
  GA `[-0,1209, -0,1147]`). `held` olanlar gerçek veto taşıyordu (`temas_hizi_hatasi`,
  `crash_artisi`, `inis_g_ihlali`); seed 44 gen05'in GA'sı sıfırı kesiyordu. Yani "0 terfi" sonucu
  teknik hatanın gölgesindeydi.
- **A1 gerçek uçuş doğrulaması (seed 43 gen1 `g001-c01`, `gen_mission_scenarios(250, seed=5015)`
  × 2 taraf, `Tier1Runner(workers=12)`, `batch_size=4`):** aday **250 satır 0 infra** (248 full,
  1 failure, 1 partial; 138,37 s), adil taban **250 satır 0 infra** (239 full, 8 partial,
  3 failure; 138,66 s); `batches` 11×21 + 19, `tasks=71`, `max_chunk=4`; `evaluate_promotion` →
  **`decision="promoted"`**, `rung="confirm250"`, `n_pairs=250`, `fuel_rel_delta=-0,026974`
  (−2,70%), `fuel_delta_kg_per_nm=-0,093712`, `fuel_ci95=[-0,095696, -0,091815]`,
  `veto_reasons=[]`, `safety.ok=true`, `n_infra_excluded={candidate:0, incumbent:0}`. Aynı havuz
  eski koşuda `n_pairs=229`, GA `[-0,095615, -0,091606]`, veto yok → `need_more` idi. Kanıt:
  `%TEMP%\ivmex\w12\d34\a1\` (`rows_candidate.json`, `rows_fair_incumbent.json`,
  `promotion_result.json`, `run_summary.json`, `verify.log`).

### Added / Changed (A5)
- **A5 — pin/test/doküman (W12.4):** `tests/test_engine_worker.py`: `DEFAULT_BATCH_SIZE == 4`
  pini (önce 512), `_PersistentPoolRunner(workers=1).batch_size == 4` ek pini, alt süreç
  snippet'i `r.batch_size == 4` (timeout 120.0 aynı); yeni regresyon testi
  `test_default_batch_size_keeps_confirm_pool_chunks_within_watchdog` (gerçek uçuş yok):
  `1 <= DEFAULT_BATCH_SIZE <= 8`, `DEFAULT_TIMEOUT_S == 120.0`, `Tier1Runner(workers=12)`
  varsayılanları, `profile.DEFAULT_BATCH_SIZE == 4` + `profile._task_count(250) == 65`,
  `plan_batches(250, workers=12)` → 11×21 + 19, `chunked(..., 4)` → 71 porsiyon (en büyük 4; ilk
  dilim 4+4+4+4+4+1, son dilim 4×4+3), eski 512'lik porsiyonla 12 dilimin de tek göreve düştüğü
  kanıtı, `Tier1Runner.run(workers=12)` sahte havuzda 71 görev / tümü ≤4 senaryo / `worker_entry`
  hedefi / her `get(timeout=120.0)` / `terminate+join`, `_PersistentPoolRunner(workers=12)` sahte
  havuzda 65 görev / tümü ≤4 / `get(timeout=120.0)`. Açıkça 512 veren testlere
  (`tests/test_runner_cli.py:25`, `tests/test_runner_cancel.py:237,274`,
  `tests/test_w10_flight.py:289`) dokunulmadı. Yeni `docs/w12_4_chunk_watchdog_duzeltmesi.md`
  (bulgu, kök neden, etki analizi, A1 doğrulaması, dürüst notlar); `docs/w12_d4_raporu.md`
  başına W12.4 notu (önceki KAPI 4 KALDI kaydı "hatalı: chunk watchdog; W12.4'te düzeltildi"
  notuyla tarihsel kayıt olarak korunur); `runner_jsbsim/README.md` 32, 45 ve 691. satırlardaki
  `batch_size=512` metinleri `batch_size=4` (varsayılan porsiyon 4, W12.4) olarak güncellendi.
  `runner_jsbsim/profile.py` `_execute_combo` docstring'indeki "batch_size=512" metni de
  `debab35` ile `batch_size=4 — W12.4, DEFAULT_BATCH_SIZE` olarak güncellendi (o commit'te
  satır 171; davranış `DEFAULT_BATCH_SIZE=4`'ü izler).
- **D4 yeniden koşuları (tamamlandı — 2026-12-28) ve geçerli KAPI 4 sonucu — KALDI:** chunk watchdog düzeltmesi sonrası seed 43 `artifacts\w12_gate4_r2` — 20/20 nesil, 0 hata, **10 696/10 696 uçuş** (`base 2000, fair 1600, atıf 400, ön eleme 3696, onay 3000`), güvenlik **65/80 = %81,25**, 81 gövde, **2 terfi** (gen1 `g001-c01` −%2,70; gen4 `g004-c00` −%0,08), 22 691,5 s (6,3 saat); şampiyon `g004-c00` (6385,9 kg). Seed 44 `artifacts\w12_gate4_seed44_r2` — 20/20 nesil, 0 hata, **9 380/9 380 uçuş** (`base 2000, fair 1600, atıf 400, ön eleme 2880, onay 2500`), güvenlik **68/80 = %85,0**, 81 gövde, **2 terfi** (gen2 `g002-c07` −%3,34; gen19 `g019-c00` −%2,76), 20 791,5 s (5,8 saat); şampiyon `g019-c00` (6175,9 kg). **Son denetim ikinci kez koşuldu** (seed **9001**, 100 senaryo, 400 uçuş, 24 işçi, `artifacts\w12_gate4_r2\w12_acceptance.json`, araç çıkışı 1; ilk 9000 denetimi hatalı/terfisiz D4 içindi ve geçersizdir): `gate4_passed=false` — **güvenlik GEÇTİ** (champion 100/100, 0 kaza/0 HL, G p90 1,9902 vs baseline 98/100, 2 HL, G p90 3,1826), **tekrarlanabilirlik GEÇTİ** (ikinci şampiyon 99/100, yakıt −%2,07, GA [−0,0784, −0,0598]); **performans KALDI** (champion 3,3177 vs baseline 3,2903 kg/nm → **+%1,11**, GA [+0,0293, +0,0441] kg/nm); **birlikte tasarım KALDI** (champion 3,3177 vs gövde-yalnız 3,2153 kg/nm → **+%3,60**; güvenlik 100/100 vs 32/100). Eşikler gevşetilmedi; sürüm 0.20.0, README düzeltmeleri ve `main`'e birleştirme **yapılmadı** ("şart tutmadı"). Teşhis: yeni sentezlenen AP aynı gövdede DEFAULT AP'ye göre +%3,60 yakıt yakıyor; `DEFAULT_WEIGHTS["fuel_per_nm_kg"]=0` olduğundan sentez yakıtı optimize etmiyor; aday gövdenin ~%2,7 kazancı buna yeniliyor.

### Verification (W12.4)
- Hedefli: `pytest -q -o addopts="" tests/test_engine_worker.py tests/test_runner_cancel.py
  tests/test_runner_cli.py tests/test_w12_d3_loop.py` → **100 passed in 371,13 s**;
  `tests/test_w10_flight.py -m "not slow and not sim"` → **19 passed, 2 deselected in 2,08 s**.
- `ruff check tests scripts` → **All checks passed!**
- Tam paket (`.venv\Scripts\python -m pytest -q`, slow/sim dâhil; addopts `-q` nedeniyle çift
  sessiz mod): **2134 test collected; exit 0 — tümü geçti**, duvar süresi **1894,8 s (31 dk
  35 sn)** (iki D4 r2 evrimiyle CPU paylaşımı); hata/flake yok.

## [Unreleased] — W12 D4 (2026-12-25; **KAPI 4 KALDI — şart tutmadı**; sürüm/`main` yok) — hatalı: chunk watchdog; W12.4'te düzeltildi (tarihsel kayıt)

> **Not (W12.4):** Bu bölümdeki 0 terfi / KAPI 4 KALDI kaydı, confirm250 havuzlarının ilk 21
> satırının chunk watchdog hatasıyla `infra_failure` yazılmasından (`DEFAULT_BATCH_SIZE=512`,
> `n_pairs=229 < 250`) kaynaklanan hatalı koşulara dayanır; tarihsel kayıt olarak korunur.
> Geçerli durum için W12.4 bölümüne ve D4 r2 koşularına bakın.

- **20 nesillik iki evrim koşusu (koordinatör):** seed 43 `artifacts\w12_gate4` — 20/20 nesil, `errors=[]`, **15 208/15 208 uçuş** (`base 2000, fair 1600, atıf 400, ön eleme 3708, onay 7500`), güvenlik **61/80 = %76,25**, 81 farklı gövde, **0 terfi**, süre 27 074,7 s (7,5 saat); seed 44 `artifacts\w12_gate4_seed44` — 20/20 nesil, `errors=[]`, **12 088/12 088 uçuş** (`base 2000, fair 1600, atıf 400, ön eleme 3588, onay 4500`), güvenlik **70/80 = %87,5**, 81 farklı gövde, **0 terfi**, süre 24 887,8 s (6,9 saat). Her iki koşuda da `promising` adaylar 250 onay havuzunda `need_more` (yakıt GA'sı sıfırı kesmiyor) ya da `held` (`temas_hizi_hatasi`/`inis_g_ihlali`) → şampiyon gen0 tabanı (6400 kg, `9b8ffda2d75f…`) kaldı.
- **9000 son denetimi — tek kez (koordinatör, `artifacts\w12_gate4\w12_acceptance.json`, seed 9000, 100 senaryo, 4×100 = 400 uçuş, `--workers 24`, araç çıkışı 1):** dört config (`baseline`, `champion`, `champion_airframe_only`, `second_champion`) birebir aynı: **98/100 tam (%98)**, 0 kaza, 2 sert iniş, G p90 3,3072, temas hızı medyanı 56,81 kt, yakıt medyan 3,3591 kg/nm. **KAPI 4 KALDI** (`gate4_passed=false`): güvenlik KALDI (`inis_g_ihlali` + `temas_hizi_hatasi` vetoları), performans KALDI (`fuel_rel_delta=+0,0000`, GA `[0, 0]`), birlikte tasarım KALDI (`+0,0000`), tekrarlanabilirlik KALDI (`+0,0000`, GA `[0, 0]`). Eşikler gevşetilmedi; sürüm 0.20.0, README düzeltmeleri ve `main`'e birleştirme **yapılmadı** ("şart tutmadı").
- **Doküman:** `docs/w12_d4_raporu.md` KAPI 4 tablosu/koşu künyesi gerçek ölçümlerle dolduruldu; `docs/w12_d3_raporu.md` §8 ve `docs/w12_3_inceleme_duzeltme_raporu.md` §6 KAPI 3 d33 sonucu (12/20 = %60) ile güncel.

## [Unreleased] — W12.3 (2026-12-25, KAPI 3 d32 sonrası iniş uyumlu aday seçimi; **KAPI 3 d33 GEÇTİ: 12/20 = %60**) 

### Added
- **A4 — iniş uyumlu ön eleme (`orchestrator/w12_loop.py`, `cli.py`):** KAPI 3 seed 47 d32
  sonucu 5/20 = %25 < %50 kaldı (hard landing/pas geçme vetoları 0; kalan vetolar
  `temas_hizi_hatasi` 13 — hepsi `touchdown_drop`: aday temas oranı 0,80–0,95 vs adil 1,00;
  medyan hız hatası 11,6–14,5 ≤ 15 kt — ve `crash_artisi` 7; aday gövde uçuşları 362/400 tam:
  25 `no_touchdown_float` + 7 kaza [6 `early_touch`, 1 `nz>9`]; adil taban 388/400 tam). Kök
  neden: aday gövde + taban-gövde AP'si float/erken temas üretiyor; eski 4 senaryoluk ön eleme
  15/16 adaya 4/4 verip iniş uyumluluğunu ayırt edemiyordu (gen2'de 16 adayın 5'i güvenli,
  eski 4 finalistin 4'ü de vetolu, güvenli 5 adayın tamamı `not_in_top4`). Düzeltme:
  `PRESCREEN_POOL_SIZE=20`, `PRESCREEN_SCENARIO_INDICES=(0,1,2,3,4,5,6,7,8,9,12,17)`,
  `PRESCREEN_SCENARIOS=12`; ön eleme `gen_mission_scenarios(20, prescreen_seed)` havuzundan
  sabit 12 senaryo seçer (grid 0–9 + MC 12,17; tohum formülü aynı: `1800 + g + 3·offset`;
  43→1800+g, 47→1812+g). `record["prescreen"]` + `pool_size: 20` + `indices: [0..9,12,17]`
  (+`scenarios: 12`, `scenario_ids` 12 kimlik, `flights/full/budget = n_ok×12`);
  `candidates_prescreened` olayı `scenarios="12"`, `pool_size="20"`, `indices` string. Aday
  `candidate["prescreen"]` yeni alanları: `no_touchdown_count` (`td_speed_error_kt` sonlu
  değil YA DA `failure_reasons` içinde `no_touchdown_float`/`goaround_abort`/`crash`),
  `goaround_count` (`goaround_abort`), `touchdown_count` (temas eden = no-touchdown olmayan
  satır), `touchdown_ratio = touchdown_count / scenarios_expected` (expected 0 → 0.0);
  `crash_count` (`crash` reason ya da `crash_cause` dolu), `hard_landing_count` (`hard_landing`
  reason); `infra_failure` satırlar hiçbir sayaca girmez. Finalist sırası **7'li**:
  `(no_rows, crash_count, no_touchdown_count, hard_landing_count, -full, objective_selected,
  index)` (satırsız sonda; objective yoksa `objective_stage1`, o da yoksa `inf`). Bütçe:
  prescreen `n_ok×12` (≤192/nesil; önce ≤64); örnek 2 nesil (14+15 sentez-ok) 2016 → **2248**
  (gen0 756→**868**, gen1 1260→**1380**), seed 47 (12 sentez-ok) 1128 → **1224**; onaysız
  nesil ≤**392** (önce 264), 250 onaylı **892**, 500 onaylı **1392**. CLI dry-run metinleri
  güncel (12 senaryo = grid 0–9 + MC 12,17; yeni finalist sırası; `n_ok×12 ≤ 192`; ön eleme
  tohumu satırı). A4 sahte doğrulaması `fake_loop_check.py` **321/321**, `ruff check
  orchestrator` temiz.
- **Koordinatör — 5 nesil retrospektif kanıtı (yeni 12 senaryo + yeni sıra; aynı AP'ler
  1040–1044 ve aynı adaylar/eval havuzları):** gen0 top4 `c09,c10,c12,c03` → 3/4 güvenli;
  gen1 `c09,c10,c08,c00` → 3/4; gen2 `c10,c11,c05,c08` → 4/4; gen3 `c02,c09,c10,c11` → 4/4;
  gen4 `c05,c07,c08,c10` → 3/4; **toplam 17/20 = %85 ≥ %50** (eski düzende 5/20 = %25;
  gen2'de 0/4 → 4/4). Dosyalar: `%TEMP%\ivmex\w12\d33\coord\retro_all_gens_summary.json`,
  `retro_all_gens.log`. Bu bir seçim düzeltmesidir; eşik değiştirilmedi; 17/20'nin 3'ü hâlâ
  crash/float (gövde/AP uyumu sınırda).
- **A5 — pin/test/doküman (W12.3):** `tests/test_w12_d3_loop.py` (39 test) W12.3 pinleri:
  `PRESCREEN_POOL_SIZE=20`, `PRESCREEN_SCENARIO_INDICES=(0..9,12,17)`,
  `PRESCREEN_SCENARIOS=12`; `_prescreen_row` `td_speed_error_kt=3.0`; aday `prescreen` tam
  sözlük (yeni `no_touchdown_count/goaround_count/touchdown_count/touchdown_ratio`, 12 kimlik,
  `scenarios_expected=12`); `record["prescreen"]` (scenarios 12, pool_size 20, indices,
  `n_ok×12`); olay `scenarios="12"`/`pool_size="20"`/`indices`; tüm bütçe ve toplam literalleri
  (2 nesil 2248 = 200+160+40+348+1500; gen0 868, gen1 1380; ladder 1368; direct promoted/held
  868; bad 368; attribution 368; screen-fail 176; base_failed 168/208; resume eski state
  868/1380/2248, özet breakdown 2000 fark 248; seed 47 1224 / prescreen 144);
  `_prescreen_record` yeni alan testleri (td None / reason / goaround → no_touchdown; hard
  reason temas sayılır; infra sayılmaz); `_prescreen_sort_key` 7'li tuple + crash →
  no_touchdown → hard → full → objective → index; `test_prescreen_finalist_order_end_to_end`
  (12 senaryo; full 152/156, bütçe 368, uçuş 356); `test_prescreen_few_synthesized_all_finalists`
  (3×12=36; bütçe 108, uçuş 100); eksik satır tutarlılığı (`len(synth)*12`, 11/12);
  `test_fitness_differentiation...` full 12; `test_prescreen_pool_separate_from_eval_and_always_twelve`
  (eski `..._always_four`; count=2'de de 12 kimlik; seed 47 m1812 12 kimlik); CLI dry-run yeni
  metin pinleri; modül docstring'leri. `tests/test_w12_d2_selection.py` (27 test):
  `PRESCREEN_SCENARIOS==12`, `PRESCREEN_POOL_SIZE==20`, `PRESCREEN_SCENARIO_INDICES` pinleri +
  `__all__`. Yeni `docs/w12_3_inceleme_duzeltme_raporu.md` (teşhis, A4 düzeltmesi, 5 nesil
  retrospektif tablosu, A5 değişiklikleri, dürüst notlar); `docs/w12_d4_raporu.md` W12.3 notu.
- **KAPI 3 gerçek koşusu (`artifacts/w12_gate3_seed47_d33`) — GEÇTİ (koordinatör, 2026-12-25; 4053,0 s = 67,6 dk, çıkış 0):** 5/5 nesil, 0 hata (`errors=[]`), **güvenlik geçen finalist 12/20 = %60,0 ≥ %50** (3/4, 3/4, 3/4, 1/4, 2/4; d32: %25), **3912/3912 uçuş** (`base 500, fair_incumbent 400, attribution 100, prescreen 912, confirm 2000`), **21 farklı gövde**, 0 terfi (şampiyon gen0 tabanı, 6400 kg, `9b8ffda2d75f…`). Aday gövde uçuşları 388/400 tam (%97; 8 float, 3 HL, 1 crash), adil taban 97/100 (%97; 1 float, 2 HL). Vetolar: `temas_hizi_hatasi` 7 (hepsi `touchdown_drop`), `crash_artisi` 1; `hard_landing_artisi` 0, `inis_g_ihlali` 0, `hiz_takibi_yetersiz` 0. Gen1–4'te `promising` adaylar (yakıt −%2,4…−%4,6, eval 19–20/20) 250 çift onay havuzunu 4 kez tetikledi (5023/5038/5053/5068; hepsi `held`; nedenler gen1 `crash_artisi`+`temas_hizi_hatasi`, gen2–4 `temas_hizi_hatasi`). **KAPI 3 GEÇİLDİ; eşikler değiştirilmedi.** Sıradaki dalga D4/KAPI 4 (20 nesillik iki koşu + 9000 son denetimi + sürüm 0.20.0) — henüz başlatılmadı.

### Verification (W12.3)
- Hedefli: `pytest -q -o addopts="" tests/test_w12_d3_loop.py tests/test_w12_d2_selection.py`
  → **66 passed in 98,44 s**; `tests/test_w12_2_gate_script.py` + `tests/test_w12_d4_acceptance.py`
  → **50 passed in 4,93 s**.
- `ruff check tests scripts` → **All checks passed!**
- Tam paket (`.venv\Scripts\python -m pytest -q`, slow/sim dâhil; addopts `-q` nedeniyle çift sessiz mod): **2133 test collected; exit 0 — tümü geçti**, duvar süresi **950,8 s (15 dk 51 sn)** (KAPI 3 d33 koşusuyla CPU paylaşımı); hata/flake yok.

## [Unreleased] — W12.2 (2026-12-24, kullanıcı incelemesi sonrası iniş odaklı düzeltme; A1/A2/A3/A4 kaynak + A5 testler/şema/ara kapı/doküman; **A2 tamamlandı**, **gerçek ara kapı GEÇTİ (5/5 otopilot, 198/200)**, **KAPI 3 tekrarı KALDI: 5/20 = %25 < %50** (`artifacts/w12_gate3_seed47_d32`; eşik gevşetilmedi, D4 başlatılmadı) — ayrıntı `docs/w12_2_inceleme_duzeltme_raporu.md`)

### Added
- **A3 — `cg_trim` sıfır-kütle pointmass (`airframe/xml_export.py`, `aircraft_xml.py`):** legacy `export_f16_variant` ve generated `export_jsbsim_aircraft` XML'lerinde `<mass_balance>` bloğuna her zaman **ilk** `<pointmass name="cg_trim">` eklenir (JSBSim indeksi 0; ağırlık `0.000` LB, konum 0,0,0 IN); payload/aviyonik varsa ondan sonra gelir; `patches`'e yazılmaz; `verify_variant`/`verify_generated_variant` `pointmass[0]` adı `cg_trim` + ağırlık 0 ve payload sırası `[cg_trim, payload-bay]` doğrulaması yapar; determinizm (iki ayrı dizin bayt-eşit) korunur. Ankraj XML sha pini yeni normaldir (`ANCHOR_XML_SHA256 = 60444ed884fa7eb77fc455ee5a0407cbdb395454f142410f0768ed21fb48fff8`).
- **A1 — fiziksel `cg_offset_m` (`runner_jsbsim/flight.py`):** sabitler `CG_OFFSET_MAX_M=0.5`, `CG_TRIM_BALLAST_MAX_LBS=800.0`, `CG_TRIM_WEIGHT_TOL_LBS=0.02`, `CG_TRIM_CG_TOL_IN=0.05`, `M_PER_INCH=0.0254`; `_cg_offset_m` (yok/None/bool→0; ±0,05; `"0.05"`/NaN/inf/|x|>0,5 → Türkçe `ValueError`); `_apply_cg_trim` iki `run_ic` (yalnız cg≠0): balast `min(800, fuel×0,5)` tanklardan düşülür (önce dış 2–3, sonra iç 0–1), `cg_trim` pointmass[0]'a yazılır, hedef CG `x_cg − delta/0.0254` (pozitif = CG ileri), ikinci `run_ic` sonrası ağırlık ±0,02 lb ve CG ±0,05 in doğrulanır (sapma → `RuntimeError`); cg=0 yolu bayt-eşit (ek yazım/ikinci `run_ic` yok; stok `variant is None` yolunda cg≠0 yok sayılır). `mass_info` ve `run_flight` `aircraft_variant.mass` yeni alanları: `cg_offset_m`, `cg_trim_ballast_lbs`, `cg_trim_x_in` (uygulanmadıysa None), `fuel_tank_lbs` (= fuel − balast; `fuel_lbs` eski anlamı korur). Ölçüm (m1500-000000 klonu, taban tanım 1×129000 N): cg −0,05 → balast 800 lb, `cg_trim_x_in` −132,3, tank 2200 lb, max_g_land 2,9478, yakıt 237,719 kg; cg 0,0 → balast 0, `cg_trim_x_in=None`, tank 3000 lb, max_g_land 1,9438, yakıt 238,536 kg; cg +0,05 → max_g_land 2,0895, yakıt 239,538 kg. **Dürüst etki:** cg fiziksel olunca varsayılan otopilotla taban kapısı 40 uçuşta 39/40 → **34/40** (6 hard_landing); A2 senteziyle çözülecek, KAPI 1/2/3 bu turda yeniden koşulmadı.
- **A4 — ön eleme ayrı tohum bandı (`orchestrator/w12_loop.py`, `cli.py`):** `prescreen_seed_for(g, base_seed) = 1800 + g + 3·offset` (`W12_PRESCREEN_SEED_BASE=1800`, `PRESCREEN_SEED_OFFSET_STRIDE=3`, `W12_PRESCREEN_SEED_MAX=1992`; 43→1800+g, 47→1812+g, 42→1926+g); ön eleme senaryoları `gen_mission_scenarios(4, prescreen_seed)` (değerlendirme havuzunun ilk 4'ü DEĞİL; `count`'tan bağımsız hep 4). Bantlar ayrık: sentez 1000–1486 · eval 1500–1776 · ön eleme 1800–1992 · onay 5000–5999. Nesil kaydı/olay/rapor: `prescreen_seed`, `eval_seed`, `prescreen.seed`, `prescreen.eval_seed`, `prescreen.scenario_ids = m1800+...`; `gen_started` ve `candidates_prescreened` olayları `prescreen_seed` taşır.
- **A4 — sayı tabanlı sert iniş toleransı (`orchestrator/selection_w12.py`, `selection.py`):** `HARD_LANDING_TOLERANCE_MIN_COUNT=1.0` (+ re-export); `allowed = max(1.0, 0.01·n)`; veto YALNIZ `cand_hl > inc_hl` VE `cand_hl > allowed`; `checks["hard_landing_artisi"]` alanları `allowed_count`, `count_exceeds_tolerance`, `rate_exceeded` (= sayı sonucu, geriye uyum), `tolerance`; `thresholds["hard_landing_tolerance_min_count"]`; `_veto_detail_lines` metni `... (izin edilen 2.50 = max(1, tolerans 0.010·n); oran 0.012; sayı aşıldı=True)`. Matris: 20'de 1 → veto yok (`need_more`/250), 2 → veto; 100'de 1 → yok, 2 → veto; 250'de 1–2 → yok, 3 → veto; delta 0 → yok; aday<taban → yok; 250'de 1 HL + %5 iyi yakıt → promoted, 3 HL → held.
- **A4 — taban gövde için nesil başına TEK sentez (`orchestrator/w12_loop.py`, `cli.py`):** `synthesize_autopilot(base_def, DEFAULT_AUTOPILOT_DEF, seed=synth_seed)` yalnız `_default_base_aircraft_def()` (= `default_aircraft_definition().to_dict()`; `morph_genes` yok; parmak izi `9b8ffda2d75f…`) ile, screened ≥1 ise nesil başına **bir kez seri** çağrılır; tüm screened adaylar aynı sentez kaydını/AP'yi paylaşır (`candidate["autopilot_source"]="base_airframe"`, ayrı kopya; `candidate["synthesis"]` ayrı kopya); `fair_incumbent` = şampiyon gövde + aynı ortak AP. Ortak sentez `ok=False` → tüm screened adaylar `synth_failed`, `errors`'a TEK kayıt (`stage="synthesis"`, `config="base"`), ön eleme çağrılmaz, yalnız şampiyon uçuşu; screened=0 → sentez hiç çağrılmaz (`calls=0`, `eligible=0`). Nesil kaydı: `autopilot_source`, `synthesis` özeti (`autopilot_source`, `airframe="base"`, `airframe_fingerprint`, `seed`, `calls`, `eligible`, `ok`, `failed`, `method`, `objective_selected`, `reasons`); olay `candidates_synthesized`: `airframe="base"`, `synthesis_airframe_fingerprint`, `autopilot_source="base_airframe"`, `synth_seed`, `synth_calls` ("0"/"1"), `workers` (geriye uyum). `synth_workers`/`resolve_synth_workers`/`_synthesis_worker`/`_synthesize_entries` API'de geriye uyum için durur. CLI dry-run/özet metinleri güncellendi (taban gövde tek sentez, ön eleme tohumu satırı, sayı tabanlı tolerans).
- **A5 — ara kapı betiği (`scripts/w12_2_autopilot_gate.py`):** kullanıcı direktifi 3: farklı tohumlarla üretilen 5 otopilotun her biri taban gövdede 40 uçuşta en az 38 tam başarı (`--seeds 1040,1041,1042,1043,1044`, `--gate-seeds 44,145`, `--count 20`, `--min-full 38`, `--aircraft example`, `--min-autopilots 5`, `--workers`, `--json artifacts/w12_2_ap_gate/w12_2_autopilot_gate.json`, `--reuse-dir`). Akış: tohum başına `synthesize_autopilot(base_def, DEFAULT_AUTOPILOT_DEF, seed=S)`; `ok`/`autopilot_def` yoksa failed (kapı `passed=False`); başarılı AP `<json dizini>/autopilots/seed_<S>.json` altına yazılır; her gate tohumu için `gen_mission_scenarios` + `run_flights` (taban gövde + AP); `summarize_gate_seed`/`aggregate_autopilot_gate`: full/partial/failure, `failure_reasons` (hard_landing, goaround_abort, crash, no_touchdown_float, temas hızı ... ayrı), `goaround_count` (reason `goaround_abort` ya da summary `go_around`; aynı uçuşta ikisi de varsa 1), `hard_landing_count`, `crash_count`, `max_g`, `max_g_land` (max/mean/n), süreler; AP kaydı `synthesis` özeti (ok/method/margins ok+GM/PM/elapsed_s/stage1 tuning havuzu/tohumu) + `autopilot_def` + `gate` bloğu; üst düzey `schema="w12_2_autopilot_gate/1"`, `aircraft`, `base_fingerprint`, `seeds`, `gate_seeds`, `count`, `min_full`, `min_autopilots`, `workers`, `reuse_dir`, `passed = all(ap_passed) and len(autopilots) >= min_autopilots`, `reason`, `passed_autopilots`, `failed_autopilots`, `total_autopilots`, `autopilots[]`, `elapsed_s`. `--reuse-dir` kayıtlı `autopilot_def` JSON'larıyla (ham / `{"autopilot_def": ...}` / `autopilots` listeli kapı JSON'u) sentezi atlar. Gerçek koşu A2 bitince **koordinatörce** yapılacak.
- **Ara kapı gerçek koşusu — GEÇTİ (koordinatör, 2026-12-24; `artifacts/w12_2_ap_gate/w12_2_autopilot_gate.json`, `elapsed_s=1675.256` ~27,9 dk, `workers=8`):** üst düzey `schema="w12_2_autopilot_gate/1"`, `aircraft="example"`, `base_fingerprint=9b8ffda2d75f566f36749311ec0bb03967686330e4dad4b2e773df0d78d23e84`, `seeds=[1040..1044]`, `gate_seeds=[44,145]`, `count=20`, `min_full=38`, `min_autopilots=5`, `passed=true`, `passed_autopilots=5`, `failed_autopilots=0`, `total_autopilots=5`. Tohumlar: **1040 39/40** (1 HL, `max_g_land` max 3,1371 / mean 1,6235, sentez 269,803 s, yapı base), **1041 40/40** (2,3138 / 1,648, 263,254 s, cascade_vs+flare_hddot+speed_accel), **1042 39/40** (partial 1 float, 2,1369 / 1,6671 / n39, 273,652 s, cascade_vs+flare_hddot+speed_accel), **1043 40/40** (2,6177 / 1,6832, 304,666 s, rate_pi), **1044 40/40** (2,1565 / 1,6151, 323,869 s, low_alt_guard+speed_accel) → **toplam 198/200 tam (%99), 0 go-around, 1 hard_landing, 1 float; 5/5 otopilot ≥38/40 → ara kapı GEÇTİ**. (JSON'daki `max_g` uçuş özeti maksimumudur; iniş G'si `max_g_land`.) KAPI 3 tekrarı sonucu aşağıdadır (bkz. KAPI 3 maddesi).
- **A5 — testler:** yeni `tests/test_w12_2_cg.py` 6 test (legacy/generated XML `cg_trim` sıra+verify+determinizm; `_cg_offset_m` doğrulama/sınırlar; `gen_mission_scenarios` cg dâhil etkin tekillik 20/20-60/60-250/250 + 250'de 12 çekirdek kopyasının cg ile ayrılması; `@pytest.mark.sim` `_setup_fdm` ağırlık korunumu/hedef CG/balast-tank ve gerçek `run_flight` m1500-000000 ↔ m1500-000005 `mass` alanları + metrik farkı); yeni `tests/test_w12_2_gate_script.py` 11 test (saf toplama/passed mantığı: 5 AP × 40 ≥38 → passed, 1 AP 37 → failed, 4 AP → failed, sentez `ok=False`/AP yok → failed, go-around/hard_landing/crash sayımları, `max_g_land`; `parse_int_list`, `fingerprint_definition` (taban `9b8ffda2d75f…`), reuse kaydet/yükle/çıkar; CLI `--help`, kullanım hataları çıkış 2, sahte dünyayla geçen/kalan kapı, JSON şeması, autopilot kaydı, `--reuse-dir` ile sentez atlama). Güncellenen pinler: `tests/test_w12_d3_loop.py` **36 → 39 test** (taban gövde tek sentez + ortak AP sözleşmesi, ortak fail tek hata + screened=0, ön eleme ayrı havuz/`count=2`'de 4 senaryo/seed 47 m1812, tüm akış/onay/CLI pinleri: 2 nesil 2016 uçuş = 200+160+40+116+1500, gen0 756, gen1 1260, seçilen g000-c02 / g001-c01, seed47 12 sentez-ok, 1128 uçuş), `tests/test_w12_d2_selection.py` **26 → 27 test** (sayı tabanlı tolerans matrisi + `HARD_LANDING_TOLERANCE_MIN_COUNT` re-export + prescreen bant formülü/ayrıklığı), `tests/test_physics_w10.py` (`ANCHOR_XML_SHA256` yeni), `tests/test_w11_aircraft_xml.py` (`cg_trim` pointmass[0] ve payload sırası). `tests/test_w12_d4_acceptance.py` 39 test değişmedi (geçiyor).
- **A5 — doküman:** yeni `docs/w12_2_inceleme_duzeltme_raporu.md` (kullanıcı bulguları → düzeltme eşlemesi, A1/A3/A4 kanıt tabloları, tolerans matrisi, tohum bantları, ara kapı tasarımı/komutu, A2/KAPI 3 bekleme bölümü, dürüst notlar); `docs/w12_d4_raporu.md` ve `docs/w12_d31_duzeltme_raporu.md` W12.2 devam notları.
- **A5 — 2. faz şema + testler + doküman (W12.2):** `contracts/schemas/autopilot_def.schema.json` **1.1.0 → 1.2.0**: opsiyonel `loop_structure` nesnesi (5 alan/enum/default, `additionalProperties:false`, kök `required` dışında; `gains` açıklaması 12 çevrim kazanımını anar); `contracts/versions.json` `autopilot_def.current=1.2.0` (`min_accepted` 1.0.0); `contracts/README.md` W12.2 sürüm notu; donmuş `contracts/examples/*` dokunulmadı. `tests/test_schema_autopilot_v110.py` x-version pini güncellendi (v1.1.0 içerik/örnek geçerli); `tests/test_contract_compat.py::test_autopilot_def_v120_is_additive_and_optional`; yeni `tests/test_w12_2_loop_structure.py` (şema 1.2.0, donmuş v1.0.0 + v1.1.0 örnekleri geçerli, `loop_structure` geçerli varyantlar, 12 geçersiz blok reddi, PX4Twin kayıpsız tur). `tests/test_w12_d2_controller.py` 20 → **27 test** (`_EG_DEFAULTS` 35 → 37; `low_speed_thr_*`; `_parse_loop_structure`; yok/varsayılan/geçersiz blokta `step` bayt-eşit; cascade_vs alçak AGL batış tavanı; low_alt_guard; pitch_rate PI anti-windup/reset; flare hddot + filtre temizliği; speed_accel ivme ileri beslemesi; düşük-hız itki desteği; `_eg_pitch_envelope` + TECS faz-5 düşük AGL atlaması; roundtrip). `tests/test_w12_d2_synthesis.py` **17 test** (FakeSim artık `flight_fn` sağlar; 14 hızlı + 2 sim + 1 slow gerçek): tam görev bütçesi s1 230 + LQR 10 = 240 (`unstable` s1 230), `segment_calls=0`, 10 senaryoluk havuz kimlikleri (seed 0/3/5/1040–1044), `loop_search` base ilk + 8 aday + seçilen `rate_pi+flare_hddot` + `loop_gains`, enerji adımları, yeni `_segment_score` sınıf/G payı testleri, `no_touchdown` alias, sahte determinizm + `flight_fn` seri (1 işçi), gerçek sentez testi yeni alan/süre pinleri (timeout <900 s). `tests/test_w12_d2_segments.py` (approach **178,7 kt / 28,75 kt / 0,672 m/s / 2,1236 G**; flare 179,8; descent **180,4 kt / 30,45 kt**; fiziksel CG m44-000000 cg −0,05), `tests/test_w12_d2_dryden.py` PIN'leri 178,7 / 0,672 / 2,1236 / 28,75. `tests/test_w10_flight.py` slow-sim WOW testi pinleri fiziksel CG'ye göre: m44-000015 AGL 5,789, vc 195,7, touchdown 764,73 sn, landing 530,28 m, max_g_land 3,0494 (`hard_landing` failure — taban otopilot), speed 80,913, alt 7519,18; m44-000000 touchdown 782,62 sn, landing 440,39 m, max_g_land 2,9478, speed 80,289, alt 7341,03 (full_success). `docs/w12_2_inceleme_duzeltme_raporu.md` A2 tamamlandı bölümü + ara kapı/KAPI 3 yer tutucuları; `docs/w12_d4_raporu.md` ve `docs/w12_d31_duzeltme_raporu.md` W12.2 devam notları.
- **A2 — sentez yeniden tasarımı (`px4_twin/synthesis.py`, `px4_twin/controller.py`) — tamamlandı:** (a) **Controller:** kök neden LQR/TECS'in faz 5'te alçak irtifada alt hedefi 0'a dalıp ~10 m/s batışa girmesiydi (52/400 pas geçme) ve düşük hızda mush/sert iniş; `_eg_pitch_envelope()` W12 zarfı tek yerde (pitch + TECS), TECS faz 5'te `AGL < p5_flat_agl_hi_ft (1100 ft)` iken devre dışı (eski gen2 LQR AP 44+145'te 40/40, önce 20 GA); düşük-hız itki desteği `low_speed_thr_kp=0.03`, `low_speed_thr_margin_kt=20.0` (`_EG_DEFAULTS` 35→37); çevrim yapısı kütüphanesi `loop_structure` (pitch_vertical direct|cascade_vs, pitch_rate p|pi, flare sink_pi|sink_pi_hddot, speed pi|pi_accel, low_alt_guard bool; 12 yeni `fw_*` kazanımı; `_parse_loop_structure`; blok yok/geçersizse bayt-eşit). (b) **Synthesis:** Aşama 1 tam görev (`run_flight(..., use_twin_commands=True, cruise_speedup=1.0)`, telemetri yok; `run_segment` çağrılmıyor, `segment_calls=0`); ayar havuzu 20'lik havuzdan deterministik sınıf örtmesiyle seçilen 10 tam görev senaryosu (`TUNING_POOL_SIZE=10`); yeni `DEFAULT_WEIGHTS` sınıf cezaları (`outcome_fail=100, go_around=40, hard_landing=40, crash=60, no_touchdown_float=30, other_failure=20, g_margin=4, g_excess=20, ...`); `_flight_score`/`_segment_score` tam görev özetiyle; 8 güvenli yapı adayı (`LOOP_CANDIDATES`: base, rate_pi, flare_hddot, rate_pi+flare_hddot, cascade_vs+flare_hddot+speed_accel, low_alt_guard+flare_hddot, low_alt_guard+speed_accel, low_alt_guard+flare_hddot+speed_accel) her tohumda koşulup en iyisi seçilir; ardından `LOOP_PARAMS` 12 → `ENERGY_PARAMS` 15 → `STRUCTURED_PARAMS` 14 koordinat inişi; `FLIGHT_CALL_BUDGET=240` (8 yapı + en çok 14 parametre + 1 onarım + 1 LQR havuz koşumu; `SEGMENT_CALL_BUDGET=108` legacy); `synthesize_autopilot(..., flight_workers=None, flight_fn=None)` + kalıcı `ProcessPoolExecutor` `_FlightRunner` (iç paralellik `W12_SYNTH_FLIGHT_WORKERS`, 8 işçi); `stage1` yeni alanlar (`flight_calls`, `flight_call_budget`, `flight_workers`, `segments`=`flights`, `loop_gains`, `loop_structure`, `loop_structure_id`, `loop_search`, `base_*`, `class_counts`, `accepted_moves`, `scenarios` 10 kayıt); `energy_guidance` 38 anahtar (mode + 37); `stage2.flight_calls`; LQR 5 tohumda da aynı havuzda Aşama 1'i geçemedi → `method="structured"`. **A2 ölçümü (5 tohum, taban gövde):** 1040 **39/40** (1 HL m145-000011 G 3,137; yapı base), 1041 **40/40** (cascade_vs+flare_hddot+speed_accel), 1042 **39/40** (1 float m145-000017; cascade_vs+flare_hddot+speed_accel), 1043 **40/40** (rate_pi), 1044 **40/40** (low_alt_guard+speed_accel) → **198/200 tam, 0 GA, 1 HL, 1 float**; süre 335–418 s; determinizm 1042 iki koşu birebir; `px4_twin.verification` 29/29; `ruff check px4_twin` temiz. Riskler: 2 non-full, doğrusal marj modeli `loop_structure`'ı kapsamıyor, LQR seçilmedi; gerçek ara kapı koordinatör koşusunda GEÇTİ (`artifacts/w12_2_ap_gate/w12_2_autopilot_gate.json`; yukarıda).

### Verification (W12.2 1. + 2. faz — tam paket dâhil)
- `ruff check tests scripts` — **All checks passed!** (`contracts/` altında Python dosyası yok; şema JSON doğrulaması testlerle).
- 1. faz hedefli koşu (`pytest -q -o addopts="" -m "not slow and not sim"`; 14 dosya: yeni `test_w12_2_cg.py`/`test_w12_2_gate_script.py`, `test_w12_d3_loop.py`, `test_w12_d2_selection.py`, `test_w12_d4_acceptance.py`, `test_flight_variant.py`, `test_physics_w10.py`, `test_w11_aircraft_xml.py`, `test_w12_d1_engine_patch.py`, `test_w12_d1_multimotor.py`, `test_w11_integration.py`, `test_baseline_gate.py`, `test_w9_fixes.py`, `test_w10_flight.py`): **275 passed, 15 deselected in 419,76 s**. Yeni CG sim testleri (`pytest -m sim tests/test_w12_2_cg.py`): **2 passed in 12,32 s**. Ara kapı testleri (`tests/test_w12_2_gate_script.py`): **11 passed**. `tests/test_w12_d2_selection.py` + `test_w12_2_gate_script.py`: 38 passed (20,57 s). `tests/test_w12_d2_selection.py` tek başına 27 test; `test_w12_d3_loop.py` 39 test (75,39 s).
- **2. faz hedefli koşu** (`pytest -q -o addopts="" -m "not slow"`; `test_w12_2_loop_structure.py`, `test_contracts.py`, `test_contract_compat.py`, `test_schema_autopilot_v110.py`, `test_w12_d2_controller.py`, `test_w12_d2_segments.py`, `test_w12_d2_dryden.py`, `test_w12_d2_synthesis.py`): **208 passed, 1 deselected in 47,74 s**; `test_w12_d2_synthesis.py` hızlı yol 14 passed (29,23 s); `test_w12_d2_controller.py` 27 passed (0,74 s); `test_w10_flight.py::test_real_flight_wow...` + segments + dryden: 36 passed (40,59 s). **Tam paket** (`pytest -q`, slow/sim dâhil; addopts `-q` → çift sessiz mod): 2133 test toplandı; ilk koşu 1 flaky `test_admin_auth.py::test_users_mode_public_routes_and_unauthenticated_401` (`ConnectionAbortedError [WinError 10053]`; izolasyonda 3/3, dosyada 25/25) → **2. koşu temiz: exit 0, 2133 passed**, duvar ~1040 s (17 dk 20 sn; KAPI 3 koşusuyla CPU paylaşımı).
- **KAPI 3 tekrarı — KALDI (koordinatör, 2026-12-24; `artifacts/w12_gate3_seed47_d32`, 3033,34 s/50,6 dk, çıkış 0):** 5/5 nesil, 0 hata, **1308/1308 uçuş** (`base 500, fair_incumbent 400, attribution 100, prescreen 308, confirm 0`), 21 farklı gövde, 0 terfi (şampiyon gen_000 tabanı 6400 kg, fp `9b8ffda2d75f…`); **güvenlik geçen finalist 5/20 = %25,0 < %50 → KAPI 3 KALDI** (nesil başına 3/4, 1/4, 0/4, 1/4, 0/4). Adil taban (şampiyon gövde + aynı AP) 388/400 tam; aday gövde uçuşları 362/400 tam (%90,5): 26 partial (25 `no_touchdown_float`, 1 `goaround_abort`), 12 failure (5 `hard_landing`, 7 `crash`: 6 `early_touch`, 1 `nz>9`). Vetolar: `temas_hizi_hatasi` 13 (hepsi `touchdown_drop`; medyan |hata| 11,6–14,5 kt ≤ 15; aday temas oranı 0,80–0,95 vs adil 1,00), `crash_artisi` 7; `hard_landing_artisi` 0, `inis_g_ihlali` 0, `hiz_takibi_yetersiz` 0. Güvenlik geçen 5 adayın hiçbiri yakıt/Pareto'da adil tabanı geçemedi (fuel_rel +0,003…+0,056) → promising yok, 0 terfi. **Uçan gerçek geometri (düzeltme):** finalist `genes` alanı istenen (adım öncesi) değerlerdir; uçan gövde ±%10 adım bandında — kanat açıklığı 9,18–10,96 m, kanat alanı 26,3–30,0 m², sweep 35,5–41,4°, `control_surface_scale` 0,85–1,15 (taban 9,96 m / 27,87 m² / 40° / 1,0). Float/kaza bileşime bağlı (float'lı adaylarda 10,96 m + 29,6–30,0 m² + sweep 35,5° + cs 0,85 uçları sık; kazaların çoğu cs 0,85–0,94). Eşik gevşetilmedi; D4 başlatılmadı. Ayrıntı `docs/w12_2_inceleme_duzeltme_raporu.md` §4.3.

## [Unreleased] — W12.1 (2026-12-24, kullanıcı geri bildirimi sonrası düzeltme dalgası; A1/A2/A3/A4 kaynak + A5 pinler/yeni testler/CI/şema/doküman; KAPI 3 seed 47 koşusu koordinatörce yapılacak — ayrıntı `docs/w12_d31_duzeltme_raporu.md`)

- **Koordinatör — KAPI 3 seed 47 gerçek koşusu (`artifacts/w12_gate3_seed47`, 2950 sn/49,2 dk):** 5/5 nesil, 0 hata, 1280/1280 uçuş (`base 500, fair_incumbent 400, attribution 100, prescreen 280, confirm 0`), 21 farklı gövde, 0 terfi; **güvenlik geçen finalist 0/20 = %0,0 < %50 → KAPI 3 KALDI** (önceki koşular %35, %45). Dürüst WOW+rollout iniş-G ölçümü aday gövde + sentezli AP uçuşlarında sınırda/üstü hard_landing (G 3,28–7,2; adil taban bile bazı nesillerde 6 HL) ortaya çıkardı; sentez (6 parça, 1040+g havuzu) aday gövdelere genelleşmiyor. Eşik gevşetilmedi; D4 başlatılmadı. Ayrıntı `docs/w12_d31_duzeltme_raporu.md` §9.

### Added
- **A1 — dürüst iniş ölçümü: grace/WOW/rollout (`runner_jsbsim/flight.py`, `runner.py` docstring):** `LANDING_GRACE_S 30→60`, `LANDING_GRACE_MAX_AGL_FT 500→1500`, `LANDING_GRACE_HDOT_FPS 1→2`, yeni `LANDING_GRACE_ROLLOUT_S=5.0` (grace içinde temas eden uçuşta ±0,5 sn iniş-G penceresi + 5 sn rollout + `landing_distance_m` tamamlanır; toplam üst sınır 760+60+5 = 825 < n_steps 840; normal uçuşta davranış bayt-eşit); temas algılama **`gear/wow ≥ 0,5`** (`TD_WOW_PROPERTY="gear/wow"`, `TD_WOW_THRESHOLD=0.5`; `_StateReader.NAMES` 20 kanal; `_state_from_raw(..., wow)` — sensor_noise kirletmez) **OR** mevcut AGL/batış kuralı. Ölçüm: dürüst iniş + 76 kN motor yaması ile taban 37/40 (3 sınırda hard_landing: m44-000011 G 3,03; m145-000004 G 3,455; m145-000019 G 3,175) → varsayılan 129 kN ile 39/40; m44-000015 (oturma AGL 5,84 ft > 5,6) artık `gear/wow` ile 765,17 sn'de temas (AGL 5,843, vc 195,5 kt, max_g_land 2,6188, landing_distance_m 529,13 m, full_success); m44-000000 temas 775,02 sn, max_g_land 1,9438, landing_distance_m 452,07 m.
- **A1 — `speed_track_rms_kt` TAS-rampa (`runner_jsbsim/flight.py`):** ölçüm artık **TAS (`vt`) − sürekli faz rampası**: `target_k(t) = spd[k−1] + (spd[k] − spd[k−1])·clamp((t − phase_start[k])/süre_k, 0, 1)` (k=1..5; `ramp_spd_kt`; kalkış sentinel 9999 → 180 kt); eski `vc` (CAS) basamak hedefi seyirde CAS/TAS ≈ 0,74'ten ~80 kt sabit eksen hatası veriyordu. Ölçüm: varsayılan taban m44-000000 79,829 kt, m44-000015 81,133 kt; W12 adayları ~62–64 kt; `alt_track_rms_ft` değişmedi. Mutlak 25 kt tavanı hâlâ karşılanmıyor (göreli +%10 çalışıyor).
- **A3 — motor bandı 0.30–1.60 + varsayılan 1×129000 N (`airframe/xml_export.py`, `definition.py`, `aircraft_xml.py`, `evolve.py`):** `ENGINE_THRUST_SCALE_BAND (0.7,1.3) → (0.30,1.60)` (toplam 38 700–206 400 N; 1×76000 = 0,589 ve 2×76000 = 1,178 bant içi → motor yaması uygulanır; 1×20000 = 0,155 ve 1×12000 = 0,093 bant dışı → açık `skip_reason`); `default_aircraft_definition()` artık `engine.count=1, max_thrust_n=129000.0` (`_DEFAULT_SINGLE_ENGINE_MAX_THRUST_N=129000.0`; stok F100-PW-229 sınıfı, ölçek 1,0 → motor dosyası kimlik/bayt-eşit; `example()` 2×76000 değişmez; `DEFAULT_ENGINE_COUNT_OVERRIDE=1` kaldı). Statik itki (A3): legacy/generated default 1×76000 → 75 990,41 N (oran 0,999874); 2×76000 → 151 980,83 N; generated `conventional` 1×76000 artık `applied True`; flying_wing/single_20k stok kopya + skip.
- **A2 — sentez havuzu, marjlar, onarım (`px4_twin/synthesis.py`, `controller.py`):** tuning havuzu **6 parça** (3 descent + 3 flare; sensor_noise senaryoları dâhil; uygun yoksa klon `m<seed>-900003` sensor_noise/approach/0,6; seed 0→1000: descent [m1000-000003, 000004, 000009], flare [000004, 000010, 000011]; seed 5→1005: [000003, 000004, 000019] / [000004, 000010, 000009]; seed 3→1003: descent [000003, 000004, 900003] / flare [000004, 000010, 000009]); `SEGMENT_CALL_BUDGET 96→108` (arama 102 + onarım 6; 17 arama adayı); `DEFAULT_WEIGHTS + hard_landing: 25.0` (`max_g_land > 3.0`); `ENERGY_PARAMS 11→13` (+`flare_td_sink_fps`, `p5_speed_margin_kt`); `_EG_DEFAULTS 31→35` (+`flare_td_sink_fps=2.0`, `flare_sched_agl_ft=90.0`, `flare_sched_agl_lo_ft=30.0`, `flare_hold_agl_ft=0.0`; `p5_speed_margin_kt 10→20` → faz-5 hız tavanı 170 kt, speedbrake eşikleri 170/190; `flare_sink_fps 5.75→7.0`); controller AGL zamanlı batış profili (7,0→2,0 ft/s; 90→30 ft) + hold AGL bandı; **seçilen yöntemin marjları**: `margins = {ok, method, points[... kanal başına *_elevator/*_throttle], worst_gain_margin_db/worst_gm_db, worst_phase_margin_deg/worst_pm_deg, ...}`, `stage1_margins` (structured) + `stage2_margins` (LQR) ayrı; `_structured_point_margins` / `_structured_margins`; structured gaz kanalı PM < 45° ise `_repair_structured_gains` (deterministik merdiven; `stage1.margin_repair`; default sentezde `fw_throttle_kp 0.001→0.002`, probe'da `kp 0.001→0.0015` + `ki 0.0004→0.0002`); `stage1.scenarios` 6 kayıt; `tuning_pool.sensor_noise`. Ölçüm: default sentez ~127–136 s, **39/40**, medyan |hata| **7,11 kt** (8,19/6,195), structured PM min **46,98°** (LQR bloğu 81,2°); probe (seed 5, 18,6 m kanat) 19/20 (+1 partial), medyan 3,62 kt, PM 47,39°; sensor_noise alt kümeleri eski 11/12 & 20/20 hard_landing → sentez **1/12 & 0/20** (td 4,83/7,86 kt); PM 30,7–33,7° → onarım 47,0°.
- **A4 — adil kıyas (`fair_incumbent`), sert iniş toleransı, fitness farklılaştırma, tohum ofseti (`orchestrator/w12_loop.py`, `selection_w12.py`, `selection.py`, `cli.py`):** (a) her finalist için ek koşum **`fair_incumbent` = şampiyon gövde + adayın sentezli AP'si** (4×count); `evaluate_promotion(cand_rows, fair_rows)` → `screening`/`evaluation`; gerçek şampiyona göre `evaluation_vs_champion` bilgi; `promising`/onay adil tabana göre; onay havuzunda şampiyon tarafı `confirm/<r1|r2>/fair_incumbent`; bütçe `{base, fair_incumbent, attribution(1×count), prescreen, confirm}` → onaysız **264**, 250 onaylı **764**, 500 onaylı **1264** (count=20, n_ok=16); `timings.fair_incumbent_s`; aday kaydı `fair_flights`, `fair_incumbent_rows_summary`, `evaluation`, `evaluation_vs_champion`; attribution blokları `airframe`/`autopilot`/`same_autopilot` + `baseline="fair_incumbent_same_autopilot"`, `autopilot_only` = fair satırları (ek uçuş yok); (b) **`HARD_LANDING_TOLERANCE_RATE=0.01`** (w12 → `selection` re-export): `hard_landing_artisi` yalnız sayı artışı VE aday oranı > %1 (250'de 1–2 → veto yok, 3 → veto; 100'de 1 = %1 → yok, 2 → veto; 20'de 1 → veto; delta 0 → yok); `checks` + `candidate_rate/incumbent_rate/tolerance/rate_exceeded`; `thresholds.hard_landing_tolerance_rate`; `_veto_detail_lines` metni; (c) **fitness**: finalist değil sentez-ok `60 + 25(1−full_rate) + 8(crash+hard) + 6·obj_norm + 0.001·index` (`_objective_norm_ranks`), sentez-fail `100+5·obj_norm`, ekran `150+0.001·i`, öneri `200+0.001·i` (düz 75/100/200/300 yığılması kalktı); (d) **tohum ofseti** `offset=base_seed mod 43` (43→0): `synth_seed_for(g,i,base_seed)=1000+g+10·offset`, `eval_seed_for(g,base_seed)=1500+g+5·offset`, `confirm_seed_for(g,base_seed)=5000+15g+2·offset` (+7 ikinci 250), `W12_SYNTH_SEED_MAX 1299→1486`, `max_generations_for_seed` (43→67, 47→66, 42→61); seed 47: 1040+g / 1520+g / 5008+15g (ikinci 5015+15g); `run_w12_generations` sınır doğrulaması (`en fazla 66/61`); CLI dry-run/summary metinleri (adil kıyas satırı, tohum ofseti, `Uçuş bütçesi : … 100 (5×20: şampiyon + 4 finalist) + adil taban 80 (4×20 fair_incumbent) + atıf 20 (airframe_only) + ön eleme ≤ 64 (n_ok×4) + onay 0/500/1000`, `Seçim kuralı` %1 tolerans, `Uçuş / bütçe` satırına `adil taban`, `--seed -1` / `--seed 47 --n 67` açık hatalar).
- **CI (`.github/workflows/ci.yml`):** `push.branches: [main, w12-onarim]` → dala push'ta `test` + `sim-flight-gate` (40 uçuşluk JSBSim taban kapısı; `workflow_dispatch`/release/PR aynen) çalışır. `yaml.safe_load` doğrulandı (`on.push.branches == ["main","w12-onarim"]`).
- **Sözleşme (`contracts/schemas/flight_summary.schema.json`, `contracts/README.md`):** `speed_track_rms_kt.description` W12.1 tanımına güncellendi (TAS − sürekli faz rampası); sürüm 1.3.0 ve `required` değişmedi; README'ye W12.1 notu eklendi.
- **A5 — testler (pinler + yeni davranış testleri):** güncellenen pinler: `tests/test_physics_w10.py` (bant 0.30–1.60; 1×76000 bant içi + export yamalı; `single_weak` 1×20000), `tests/test_flight_variant.py` (`test_single_20000_definition_engine_patch_skipped_explicitly`), `tests/test_w12_d1_engine_patch.py` (`conventional` artık `applied True`; sentetik `single_20k` skip), `tests/test_w12_d1_multimotor.py` (bant; 1×76000 içeride; 20000/flying_wing dışarıda), `tests/test_w11_integration.py` (conventional applied / flying_wing skip), `tests/test_baseline_gate.py` (`example` 129000), `tests/test_w9_fixes.py` (grace 60/1500/2,0/rollout 5,0), `tests/test_w10_flight.py` (hdot 2,0; AGL 1500; 1,99→True/2,01→False), `tests/test_w12_d2_controller.py` (`_EG_DEFAULTS 35`, p5 marjı 20 → tavan 170, speedbrake 170/190, flare 7,0 → 0,01204/0,01404), `tests/test_w12_d2_synthesis.py` (bütçe 108, `ENERGY_PARAMS 13`, `hard_landing` ağırlığı, havuz 6 parça + klon `m1003-900003` + `_pool_scenarios_meta`, eg 36 anahtar, `stage2.segment_calls 6`, `margins` seçilen yöntem + `stage1_margins`/`stage2_margins` + `margin_repair`, unstable → structured `ok=True` PM 46,18° / LQR GM −8,17 dB, slow gerçek sentez havuzu/marjları), `tests/test_w12_d2_segments.py` (approach 182,9 kt / 32,91 / 0,666 m/s / 2,0103), `tests/test_w12_d2_dryden.py` (PIN 182,9 / 0,666 / 2,0103 / 32,91), `tests/test_w12_d2_codesign.py` (varsayılan 129 kN → CG 0,309; `box_boundary.ok=True` uyarı yok), `tests/test_w12_d2_selection.py` (`test_veto_hard_landing` tolerans matrisi + `HARD_LANDING_TOLERANCE_RATE`), `tests/test_w12_d3_loop.py` (36 test: fair_incumbent rolü/çağrıları/attribution/onay, bütçe 2020 = 200+160+40+120+1500; seed 47; fitness; CLI metinleri), `tests/test_w12_d4_acceptance.py` (1/100 toleranslı, 2/100 veto). **Yeni testler:** `test_w10_flight.py::test_wow_property_state_reader_and_clean_sensor_channel` + `@slow @sim test_real_flight_wow_touchdown_grace_rollout_and_tas_speed_track`; `test_w12_d2_controller.py::test_flare_law_agl_scheduled_sink_profile_and_hold_agl_band`; `test_w12_d2_synthesis.py::test_structured_point_margins_throttle_pm_and_repair_helpers` + `@sim test_sim_structured_point_margins_throttle_pm_and_repair`; `test_w12_d3_loop.py::test_seed_offset_47_shifts_synth_eval_confirm_and_generation_limit` + `test_fitness_differentiation_objective_norm_and_stage_values`; `test_baseline_gate.py::test_default_aircraft_definition_single_engine_129000_matches_flying_engine`.
- **A5 — doküman:** `docs/w12_d31_duzeltme_raporu.md` (kullanıcı geri bildirimi → düzeltme eşlemesi, önce/sonra ölçüm tabloları, KAPI 1/KAPI 2 D3.1 doğrulama tabloları, KAPI 3 seed 47 komutu ve beklenen bütçe, kalan eksikler).
- **Doğrulama (W12.1):** `ruff check .` temiz; KAPI 1 `baseline_gate.py --mode all --json artifacts/w12_gate1/gate1_d31.json` → **GEÇTİ** (gate 39/40, continuity fark 0, symmetry %0,0000, static 151,98/152,00 kN oran 0,9999; 41,06 s); KAPI 2: `default_synth_gate_d31.json` 39/40 (medyan 7,11 kt), `default_base_gate_d31.json` 39/40, `test_w12_d2_linear.py` 5 + `test_w12_d2_codesign.py` 23 + `test_w12_d2_selection.py` 26 = 54 passed (47,92 s); tam paket **2087 passed in 540,92 s (9 dk 00 sn)** (slow dâhil: gerçek sentez 124,74 s + yeni gerçek WOW/TAS uçuşu 8,80 s; ilk tam koşuda 2086 passed + 1 flaky `test_admin_security.py::test_origin_validation_blocks_cross_origin` `ConnectionAbortedError [WinError 10053]` — izolasyonda 3/3 ve dosyada 21/21 geçti; ikinci tam koşu temiz 2087 passed); `-m "not slow"` ön koşu 2084 passed (419,47 s) + 2 slow test. JSON özet: `artifacts/w12_gate2/kapi2_d31_dogrulama.json`.

## [Unreleased] — W12 D4 (2026-12-23; **KAPI 4 BAŞLATILMADI** — KAPI 3 güvenlik oranı satırında kaldı: ilk koşu 7/20=%35, ön eleme + ortak sentez tohumu düzeltmesi sonrası `artifacts/w12_gate3` 9/20=%45 < %50; diğer KAPI 3 satırları geçti: 5/5 nesil, 0 hata, 21 gövde, 1996/1996 uçuş. Plan kuralı "bir kapı geçilmeden sonraki dalga başlamaz" gereği 20 nesillik koşular + 9000 son denetimi + sürüm yapılmadı; kabul aracı `scripts/w12_acceptance.py` + `docs/w12_d4_raporu.md` hazır bekliyor. Eşikler gevşetilmedi.)
- **Koordinatör — KAPI 3 ikinci gerçek koşu (`artifacts/w12_gate3`, 2501 sn, 41,7 dk):** prescreen + ortak tohum (1000+g) + yeni finalist sırası ile: 5/5 nesil, 0 hata, `flights_total = flight_budget = 1996` (`base 500, attribution 200, prescreen 296, confirm 1000`), 21 farklı gövde, 0 terfi (gen_000 taban şampiyon kaldı; gen_000 ve gen_003'teki umut veren adaylar 250 çiftlik onay havuzunda `hard_landing_artisi` / `inis_g_ihlali` vetosuyla held), **güvenlik geçen finalist 9/20 = %45,0 < %50 → KAPI 3 KALDI** (ilk koşu 7/20 = %35). Nesil güvenlikleri: 2/4, 1/4, 0/4, 2/4, 4/4. D4 koşuları başlatılmadı; `main`'e birleştirme ve sürüm yok. Tam paket **2078 passed** (422,8 sn), `ruff check .` temiz. Ayrıntı: `docs/w12_d3_raporu.md` §5, `docs/w12_d4_raporu.md` başlık notu.

### Added
- **A5 — son denetim (KAPI 4) kabul aracı `scripts/w12_acceptance.py`:** bir/iki w12 koşusunun şampiyonunu tek son denetim havuzunda (`gen_mission_scenarios(count, seed=9000)`, 9000–9099 bandı **yalnız burada, bir kez**) tabana karşı sınar; `run_generation` slim (CRN, `use_twin_commands=True`, telemetri/snapshot yok, `screen=False`) ile 4 konfigürasyon: `baseline` (`default_aircraft_definition()` + `DEFAULT_AUTOPILOT_DEF`), `champion`, `champion_airframe_only` (şampiyon gövde + `DEFAULT_AUTOPILOT_DEF`; birlikte tasarım kanıtı), `second_champion` (opsiyonel `--second-run-root`; tekrarlanabilirlik) → 300/400 uçuş. CLI: `--run-root` (zorunlu; şampiyon `w12_report.json` yoksa `w12_state.json`'dan; `strategy="w12"`/`score_version="w12-v1"` değilse çıkış 2), `--second-run-root`, `--seed` (9000–9099 zorunlu), `--count` (100), `--workers` (varsayılan `resolve_workers()`), `--out` (`<run-root>/acceptance`), `--json` (`<run-root>/w12_acceptance.json`), `--baseline example`, `--cruise-speedup`; `--skip-flights` yok. Çıkış: 0 KAPI 4 geçti, 1 kaldı, 2 kullanım/girdi hatası; JSON kalsa da yazılır. `main(argv, run_fn=None)` test enjeksiyonu; `evaluate_acceptance(baseline_rows, champion_rows, airframe_only_rows=None, second_champion_rows=None, *, seed=9000, count=100)` saf fonksiyon → `{schema:"w12_acceptance/1", score_version:"w12-v1", seed, count, configs:{her biri `summarize_config`: full/partial/failure/full_rate/crash_count/hard_landing_count/max_g_land_p90/td_speed_error_abs_median_kt/fuel_per_nm_kg_median/flights/n_infra_excluded`}, criteria:{safety, performance, codesign, reproducibility}, gate4_passed, failures, thresholds, generated_at}`. Kriterler: **güvenlik** `full_rate ≥ 0,97` + `evaluate_safety(champion, baseline).ok`; **performans** `evaluate_promotion(..., bootstrap_samples=2000)`: `fuel_rel_delta ≤ −0,05` + `fuel_ci95[1] < 0` (`decision` kabul kriteri değil; n=100<250 → `need_more` bilgi amaçlı); **birlikte tasarım** şampiyon yakıt medyanı < `champion_airframe_only` medyanı (ya da `fuel_rel_delta < 0`) + `full_rate ≥`, kaza/sert iniş `≤`; **tekrarlanabilirlik** ikinci şampiyon vs taban: `fuel_rel_delta < 0` + `fuel_ci95[1] < 0` + (`evaluate_safety` ok ya da `full_rate ≥` taban). Eksik koşu atlanamaz: `codesign`/`reproducibility` `None` → `gate4_passed=False` + `failures`'a açık satır.
- **A5 — testler:** yeni `tests/test_w12_d4_acceptance.py` (39 test, ~3 s; sentetik satırlarla uçuşsuz: geçen tam senaryo + JSON/anahtar şeması, determinizm, güvenlik %96/%97 sınırı, kaza artışı, G p90 3,3 ve 3,0 sınırı, göreli G veto değil, yakıt −%4, GA sıfırı içeriyor, yakıt verisi yok, birlikte tasarım iki yön, tekrarlanabilirlik (geçemiyor/GA/OR kuralı iki yol), `infra_failure` dışlama, boş şampiyon, `summarize_config` metrik/yedek, `load_champion` rapor önceliği/state yedeği/hatalar, CLI `--help`/eksik argüman/geçersiz değerler/eksik dosyalar, sahte `run_fn` ile 0/1/2, JSON anahtarları, `flight_summaries.json` dosyasından okuma, uyarılar).
- **A5 — doküman:** `docs/w12_d4_raporu.md` iskeleti (KAPI 4 tablosu "koşu sonrası" sütunlarıyla, koşu komutları, araç sözleşmesi, KAPI 3→D4 girdisi, README LQR/MPC/Tier-2 iddia taraması ve gerçek durum, sürüm kapanışı kontrol listesi). **README'ye ve sürüm numarasına bu hazırlıkta dokunulmadı** (KAPI 4 sonucuna bağlı).
- **Doğrulama (D4 hazırlık):** `ruff check scripts/w12_acceptance.py tests/test_w12_d4_acceptance.py` (ve `ruff check .`) temiz; `tests/test_w12_d4_acceptance.py` 39 passed (~3 s); tam paket ve KAPI 4 gerçek koşuları koordinatörce yapılacak (KAPI 3 koşusu arka planda — ağır sim/pytest koşulmadı).

## [Unreleased] — W12 D3 (2026-12-23, evrim döngüsünü birleştir; KAPI 3 ilk gerçek 5 nesillik koşu `artifacts/w12_gate3_fail_safety` güvenlik 7/20 = %35 < %50 ile KALDI → ortak sentez tohumu + uçuş ön elemesi düzeltmesi; yeniden koşu `artifacts/w12_gate3` koordinatörde — komut, kanıt ve tablo `docs/w12_d3_raporu.md` §5; sahte-fonksiyonlu doğrulama 34/34)

### Added
- **A4 — yeni evrim döngüsü (`orchestrator/w12_loop.py`):** `run_w12_generations(n_generations=2, count=20, base_seed=43, max_minutes=30.0, out_root=None, *, resume=False, layout="conventional", workers=None, synth_workers=None, cruise_speedup=1.0, propose_fn=None, screen_fn=None, synthesize_fn=None, run_fn=None)` — `--strategy w12`. Nesil akışı: **16 aday** (8 CMA-ES + 4 arşiv/elit [arşiv boşsa CMA dolgusu] + 4 LHS çeşitlilik) → `propose_airframe(parent=şampiyon, genes, max_step=0.10)` → `screen_definition` → `synthesize_autopilot(cand_def, DEFAULT_AUTOPILOT_DEF, seed)` (ProcessPool ≤ 8; `synth_seed = 1000 + ((g·40 + j·3) mod 300)` → 1000–1299 tekil) → 4 finalist (`objective.selected` küçük iyi) → şampiyon + 4 finalist aynı `count` senaryoda (`eval_seed=1500+g`, CRN, slim `run_generation`: `use_twin_commands=True, write_telemetry=False, write_snapshot=False, screen=False`, `workers`) → `evaluate_promotion` (20 çift) → umut veren en iyi (`safety.ok` & veto yok & (`fuel_delta < 0` | `pareto.candidate_dominates`)) → 250 çift onay (`confirm_seed=5000+15g`; `need_more/500` ise +250 çift `+7` → 500 çift → `promoted`/`held`) → attribution (en iyi finalist için 4 blok: `combined`/`champion`/`airframe_only`=`DEFAULT_AUTOPILOT_DEF`/`autopilot_only`=şampiyon gövde+aday otopilot; diğer finalistlerde yalnız `combined`) → CMA-ES güncellemesi (yalnız 8 CMA örneği; fitness: uçan+güvenlik geçti → `fuel_rel_delta`, vetolu `10+0.1·kod`, uçuş hatası 50, finalist değil 75, sentez 100, ekran 200, öneri 300) → arşiv (terfide eski şampiyon + güvenliği geçen finalistler; parmak izi tekilleştirme; `ARCHIVE_MAX=24`) → state/rapor/olaylar (`w12_state.json` atomik `schema="w12_state/1"`, `w12_report.json` `schema="w12_report/1"`, `w12_events.jsonl`; her kayıtta `strategy="w12"`, `score_version="w12-v1"`). Eleme yolları: `propose_failed`, `screen_failed`, parmak izi çakışmasında tohumlu jitter (1 kez) → `duplicate_fingerprint`, `synth_failed`, finalist uçuşu istisnası `flight_error` + `errors` kaydı (nesil sürer); gen 0 şampiyon uçuşu → `stopped_reason="base_failed"`. Determinizm: tüm tohumlar `derive_seed(base_seed, g, purpose)` (sha256); iki taze koşu süre alanları dışında aynı. Resume: eksik/bozuk/yanlış sürüm açık hata; state parametreleri argümana üstün; terminal `completed`/`base_failed` yeni iş yapmaz; `time_budget` taze bütçeyle sürer; `max_minutes` nesil sınırında. `niches.conventional{champion,archive,generations}`; sabit aksiyon tablosu yön vermez (`actions_info`/`actions_coverage.used_for_direction=False`); D3'te yalnız `layout="conventional"`. Bütçe: taban 5×`count` (100) + atıf 2×`count` (40) + onay 0/500/1000; `flights_total`, `flight_budget`, `flight_budget_breakdown` raporda.
- **A4 — hafif CMA-ES (`orchestrator/w12_cma.py`):** `W12CmaEs` (μ/μ_w, λ)-CMA-ES (λ=8, μ=4, σ0=0.25; saf numpy; [0,1]^10 kırpım; `sample/ask/tell/to_dict/from_dict`; tohum çağıranda; σ ∈ [1e-4, 1.0]).
- **A4 — işçi çözümü (`orchestrator/workers.py`):** `resolve_workers(workers=None)` — açık değer → `EVO_WORKERS` (pozitif tamsayı) → `max(1, cpu_count−4)`; `run0.run_generation`/`evolve_generation`/`run_mini_generation` ve `multigen.run_generations` `workers=None` → `min(count, resolve_workers())`; `WORKERS_CEILING=5` yalnız tarihsel sabit. `w12_loop.resolve_synth_workers`: `W12_SYNTH_WORKERS` / `EVO_WORKERS` / `resolve_workers()`, **≤ 8** (1 = seri).
- **A4 — CLI (`orchestrator/cli.py`):** `run-gens --strategy {w12, legacy}` (varsayılan **w12**), `--workers`; w12 dry-run planı; w12'de `--layout` yalnız `conventional`, `--no-paired`/`--init-from`/`--base-fallback` açık hata (çıkış 2), `--no-early-stop` yok sayılır (stderr notu); `base_failed` çıkış 2; `status --root` `w12_state.json`/`w12_report.json` varsa W12 özeti basar. `legacy` eski `multigen.run_generations` yolunu birebir çağırır (rapora `strategy="legacy"`, `score_version="w10-v1"` eklenir).
- **A4 — seçim kalibrasyonu (`orchestrator/selection_w12.py`; `SCORE_VERSION="w12-v1"` kaldı):** gerçek 1 nesillik duman (479,5 s; 16/16 sentez, 140 uçuş, 0 hata, 5 gövde) iki kuralın kalibre edilmediğini gösterdi: (a) `inis_g_ihlali` artık **yalnız mutlak** p90 > 3,0 G (göreli üstünlük veto değil, bilgi alanı `relative_above`; `rel_violation` kaldırıldı); (b) `hiz_takibi_yetersiz` göreli +%10 her durumda, mutlak 25 kt tavanı **koşullu** (yalnız şampiyon medyanı da ≤ 25 kt ise; `abs_cap_applies`; şampiyonda metrik yoksa yalnız tavan). `thresholds`: `landing_g_relative_is_veto=False`, `speed_track_abs_cap_requires_incumbent_within_cap=True`. Duman yeniden değerlendirmesi: güvenlik geçen **0/4 → 1/4** (c03: 20/20 full, yakıt −%1,76, GA [−0,0657, −0,0516], td 4,35 kt, G p90 2,12 ≤ 3,0, hız 101,97 ≤ 1,10×107,61) → onay tetiklenir (need_more/250); c09 mutlak G 3,6441 → veto sürer.
- **A5 — testler:** yeni `tests/test_w12_d3_loop.py` (KAPI 3 düzeltmesiyle 34 test — ilk teslimde 27; `prescreen_fn=fake_prescreen` dâhil; sahte propose/screen/synthesize/run ile: aday akışı 8+4+4, tohum bantları, `run_fn` CRN/slim sözleşmesi, eleme yolları + jitter + `flight_error` + `base_failed`, 250→500 onay kademesi + 250'de doğrudan promoted/held + `no_promising` + `evaluate_promotion` çağrı sözleşmesi (meta `{empty_kg, score_version}`, `n_flights` yok, 20/250/500 satır), attribution 4 blok + diğer finalistler, arşiv tekilleştirme/tavan, `W12CmaEs` sözleşmesi, determinizm, resume/terminal resume/state hataları/`time_budget`+resume, parametre doğrulama, `resolve_workers`/`resolve_synth_workers`, CLI w12 dry-run/hatalar/legacy yönlendirmesi/`status`/`--resume` eksik state, sürüm engeli, legacy rapor `strategy="legacy"`+`score_version="w10-v1"`).
- **A5 — doküman:** `docs/w12_d3_raporu.md` (A4 tasarım özeti, kalibrasyon gerekçesi + önce/sonra tablosu, pin tablosu, test sonuçları, KAPI 3 komutu ve ölçülecekler); `README.md` w12 komut örneği.

### Changed
- **KAPI 3 düzeltmesi — ortak sentez tohumu + uçuş ön elemesi (`orchestrator/w12_loop.py`, `orchestrator/cli.py`; commit'siz working tree):** İlk gerçek 5 nesillik koşu (`artifacts/w12_gate3_fail_safety`) 0 altyapı hatasıyla tamamlandı (5 nesil, 3200/3200 uçuş = taban 500 + atıf 200 + onay 2500, 21 gövde, 48,5 dk, 1 terfi: gen_004 `g004-c09` boş 6315,1 kg; onay 250 çift rel −%0,87, GA [−0,0338, −0,0253]) ama **güvenlik geçen finalist oranı 7/20 = %35 < %50** satırında KALDI (20 finalistin 13'ü vetolu: `hard_landing_artisi` 12, `temas_hizi_hatasi` 11, `crash_artisi` 9, `inis_g_ihlali` 6; 400 değerlendirme uçuşunun 113'ü full dışı: `no_touchdown_float` 54, `hard_landing` 33, `crash` 17, `goaround_abort` 9; 20 senaryoda güvenliği geçen 4 aday 250 çiftlik onay havuzunda güvenlik vetosu aldı). Kök neden: (a) aday başına farklı sentez tohumu (`1000 + ((g·40 + j·3) mod 300)`) → farklı ayar havuzlarından gelen, kıyaslanamayan `objective_selected` (ör. gen_000'de obj 155,48 → %15 full; gen_004'te en kötü objective'li c09 terfi etti); (b) segment objective'i tam görevi temsil etmiyor (kaza/sert iniş/`no_touchdown_float` finalist seçiminde görünmüyordu). Düzeltme: **ortak sentez tohumu** `synth_seed_for(g, j) = 1000 + g` (j'den bağımsız; nesil içi 16 aday aynı ayar havuzu → objective kıyaslanabilir; gen başına tek tohum 1000–1066); **uçuş ön elemesi (prescreen):** sentez-ok TÜM adaylar değerlendirme havuzunun ilk 4 senaryosunda (`gen_mission_scenarios(count, eval_seed)[:4]`) paralel slim tam görev uçuşuyla koşulur — varsayılan `_prescreen_candidates` → `multiprocessing.Pool(resolve_workers())` + `worker_entry`; test enjeksiyonu `prescreen_fn(configs, scenarios, *, workers)`; `PRESCREEN_SCENARIOS=4`, `PRESCREEN_TASK_TIMEOUT_S=180.0`; aday kaydı `prescreen{flights, full, partial, failure, crash_count, hard_landing_count, full_rate, scenario_ids, scenarios_expected, error}` (eksik/bozuk satır full sayılmaz, `errors`'a yazılmaz — aday eleme kanıtı); bütçe `flight_budget_breakdown` → `{base, attribution, confirm, prescreen}` (prescreen = n_ok×4 ≤ 64/nesil; `flights_total`/`flight_budget` prescreen'i içerir); `timings["prescreen_s"]`, `counts["prescreened"]`, nesil kaydı `prescreen{candidates, scenarios, scenario_ids, flights, full, budget}`, olay `candidates_prescreened`; eski state (`flight_budget_breakdown`'da `prescreen` yok) resume'da 0 ile yüklenir; `run_w12_generations(..., prescreen_fn=None)`; **yeni finalist sırası** `_prescreen_sort_key = (satır var mı, crash+hard_landing asc, full desc, objective_selected asc, index asc)` → ilk 4 (≤4 sentez-ok → hepsi; prescreen yine koşulur). CLI dry-run: `Sentez tohumları : 1000 + g (nesil içi TÜM adaylar aynı ayar havuzu)`, yeni `Ön eleme` satırı, `Uçuş bütçesi : nesil başına 100 (5×20) + atıf 40 + ön eleme ≤ 64 (n_ok×4) + onay 0/500/1000`; koşum özeti `Uçuş / bütçe` satırına `ön eleme` eklendi. **A5:** `tests/test_w12_d3_loop.py` harness'ı `prescreen_fn=fake_prescreen` geçirir (gerçek havuz açılmaz); güncel pinler (ortak tohum, finalist sırası, bütçe/uçuş: 2 nesil 1900 = 200+80+1500+120 [gen0 14 sentez-ok → 56, gen1 16 → 64], gen0 696 / gen1 1204 uçuş; ladder 1196; promoted/held 696; no_promising 196; attribution 196; screen_fail 88; synth_fail uçuş 108; base_failed kaydında prescreen 56) + 7 yeni test (prescreen çağrı sözleşmesi + `candidates_prescreened` olayı, `_prescreen_record`/`_prescreen_sort_key`/`_select_finalists`, uçtan uca finalist sırası, ≤4 sentez-ok, eksik satırda bütçe/uçuş tutarlılığı, eski state resume'da `prescreen=0`, ortak sentez tohumu 1000/1001) → **34 test**. Kanıt, veto dağılımı, kök neden ve yeniden koşu notu: `docs/w12_d3_raporu.md` §5. README komut örneği değişmedi.
- **A5 — kırılan pinler (gerekçeli; ayrıntı `docs/w12_d3_raporu.md` §3):** `tests/test_run0.py` (`test_mini_generation_caps_workers_at_ceiling` `EVO_WORKERS=5`; yeni `test_mini_generation_default_workers_follow_resolve_workers` 9 işçi ve `test_generation_explicit_workers_kwarg` `workers=3`; iki mevcut testte `EVO_WORKERS=8` CI sağlamlığı), `tests/test_multigen.py` (workers pini + `EVO_WORKERS=8`), `tests/test_w10_morph.py` (`EVO_WORKERS=8`), `tests/test_cli.py` (parser `strategy=="w12"`/`workers is None`; legacy yolu sınayan 6 testin `run-gens` çağrılarına `--strategy legacy`), `tests/test_w11_integration.py` (layout CLI testi `--strategy legacy`), `tests/test_w12_d2_selection.py` (göreli G artık veto değil → `veto_reasons==[]`, `decision=="promoted"`, `relative_above is True`; koşullu hız tavanı 107,6→102 veto yok / 107,6→130 yalnız göreli / 25,0→25,5 abs veto; `thresholds` iki yeni anahtar; `_veto_detail_lines` metni).
- **Doğrulama:** `ruff check .` temiz; hedefli set **404 passed, 1 deselected (slow), 163,09 s**; `tests/test_w12_d3_loop.py` 27 passed (~39 s; KAPI 3 düzeltmesi sonrası **34 passed** — yukarıdaki düzeltme maddesi); tam paket (D3 ilk teslim) **2032 passed in 421,48 s (7 dk 01 sn)**, 0 kırık/0 atlama (D2: 2003 passed; +29 test). KAPI 3 gerçek koşu: `python -m orchestrator.cli run-gens --strategy w12 --n 5 --count 20 --seed 43 --root artifacts\w12_gate3 --max-minutes 0` (koordinatör; ölçüm sonrası `docs/w12_d3_raporu.md` §5 tablosu doldurulacak). **Düzeltme sonrası doğrulama:** `ruff check tests\test_w12_d3_loop.py tests\test_w12_d4_acceptance.py` temiz; yalnız bu iki dosya koşuldu (`test_w12_d4_acceptance.py` 39 passed; KAPI 3 yeniden koşusu arka planda olduğu için tam paket koşulmadı; statik taramada `test_w12_d3_loop.py`/`test_w12_d4_acceptance.py` dışında etkilenen eski pin yok).

## [Unreleased] — W12 D2 (2026-12-23, yapı taşları; KAPI 2: 6/7 satır GEÇTİ, "uçuş hızı" KISMİ — etiketler 40/40 aynı, hız 1,62–1,80× < 2×; ayrıntı `docs/w12_d2_raporu.md`)

### Added
- **A1 — özet alanları (`runner_jsbsim/flight.py`, `runner.py`):** `fuel_used_kg`, `distance_nm`, `fuel_per_nm_kg` (`fuel/distance`), `td_speed_error_kt` (`touchdown vc_kt − 150`; temas yoksa None), `speed_track_rms_kt` / `alt_track_rms_ft` (hava fazları 1–5 izleme RMS'i), `control_saturation_frac` (0..1), ek `landing_distance_m` (temas→rollout, m); `runner.summarize` kw-only yeni alanlar + doğrulama/türetim, `worker_entry` aktarımı, `_dropped_summary` güvenli. Ölçüm: sağlam taban sentezli 38/40'ta medyan |temas hızı hatası| **3,44 kt** (taban otopilot 57,51 kt).
- **A1 — doğrusallaştırma (`runner_jsbsim/linear.py`):** `linearize_aircraft(aircraft_def, points)` — `do_trim(FULL)` + `FGLinearization` (12 durum × 4 FCS komutu; `fcs_states_included=False`), 6 nokta 5000–22000 ft / 200–450 kt, artık ivme kontrolü, merkezî sonlu fark (h=1e-4) mod karşılaştırması (`finite_diff_check.within_10pct`), kısa periyot/phugoid/holland roll/spiral/yatış sönümü; hatalı nokta `ok=False` + `reason`; deterministik. Ölçüm: 6/6 ok, en büyük göreli fark **%6,75** (< %10), `fcs_states_included=False`.
- **A1 — görev parçaları (`runner_jsbsim/segments.py`):** `run_segment(kind, scenario, autopilot_def, aircraft_def)` — `takeoff`, `approach`, `flare` ve W12 D2 ek `descent` (faz 3→5, 22 000 ft/450 kt IC, ~1,7 s duvar); sabit 21 anahtarlık sözlük (`ok`, `outcome_ok`, temas/temas hızı hatası/batış/G, yakıt/mesafe/RMS/doygunluk, `reason`, `elapsed_s` + bilgi alanları); geçersiz tür `ValueError`; deterministik.
- **A1 — tohumlu Dryden türbülansı (`runner_jsbsim/turbulence.py`):** opsiyonel `scenario.wind.turbulence = {model?: "dryden", intensity ≥ 0 (zorunlu, σ_w kt), seed? ≥ 0}` → `DrydenTurbulence` (MIL-F-8785C ölçek uzunlukları/σ oranları, 120 Hz ayrık filtre, NED dönüşü, `random.Random(seed)`); blok yoksa eski sinüs rüzgâr modeli bayt-eşit (D1 approach pini 182,8 kt / 0,491 m/s / 2,0534 G değişmedi); geçersiz blok Türkçe `ValueError`.
- **A1 — hız (S11, `flight.py`):** `_StateReader` (FGPropertyNode `get_double_value`, adım başına tek durum okuması, sahte FDM'de eski yola düşüş), `_BaselineAutopilot` önbellekli `_write_fast`/`_write_nodes` (F16 kanal sınırları, çok motorlu gaz fan-out'u korunur), filtre katsayıları dt başına bir kez, gürültüsüz hızlı yol, telemetri kapalıyken gereksiz iş atlama. Ölçüm: tek uçuş duvar 7,56→4,20 s (**1,80×**), CPU 7,38→4,11 s (1,80×) (A1: CPU 1,85–1,90× / duvar 2,0–2,1×); 40 uçuş paralel kapı duvarı 32,75→20,25 s (**1,62×**); 40/40 outcome etiketi + `max_g` + `touchdown_vc_kt` D1 ile birebir aynı. Hedef 2× karşılanmadı → Numba/Rust önerisi (darboğaz `twin.step` ~%43, `fdm.run` ~%24, işçi başlangıcı).
- **A2 — otopilot sentezi (`px4_twin/synthesis.py`):** `synthesize_autopilot(aircraft_def, base_autopilot, *, weights=None, seed=0)` → `{ok, autopilot_def, method: "structured"|"lqr", margins, trim_points, reasons, stage1, stage2, objective, elapsed_s}`. Aşama 1: 11 W12 enerji parametresi + 14 yapısal kazanım, `run_segment("descent")` + `run_segment("flare")` havuzu (`gen_mission_scenarios(20, seed=1000+(seed mod 1000))`, 2 descent + 2 flare), 96 parça çağrısı bütçesi, deterministik tohumlu koordinat inişi (~102–107 s). Aşama 2: 5 nokta LQR (`solve_continuous_are`) + TECS çizelgesi + döngü marjları (GM ≥ 6 dB, PM ≥ 45°; sentinel 100 dB/180°); LQR ancak aynı havuzda Aşama 1'i geçerse seçilir (ölçüm: iki uçakta da `structured`; GM 100 dB / PM 81,2° ve 87,4°). Aday tanımlara opt-in `energy_guidance={"mode":"w12", 31 parametre}` + `flare_authority="twin"` yazılır; `gain_schedule` (`tecs` + `point_i`) yalnız LQR seçilirse eklenir. `weights` doğrulama, taban tanım mutasyonsuz. Ölçüm: varsayılan uçak seed=0 ile 40 uçuş **38/40** (medyan |hata| 3,44 kt); 18,6 m kanat seed=5 ile yeni havuz (tohum 1100 × 20) **19/20** (taban otopilot 8/20; medyan |hata| 8,21 kt).
- **A2 — ikiz controller yeni yolları (`px4_twin/controller.py`):** opt-in `energy_guidance` (mode "w12": faz 3–5 hız tavanı korumalı irtifa yasası; `vc > v_max` → oransal burun-yukarı + `speed_cap_max_rad` sınırı; faz 4 AGL-margin enterpolasyonu; faz 5 flat blend; gear-up guard; hız tavanına bağlı speedbrake; W12 flare/hold-off PI + yapışkan latch + anti-windup), opt-in `flare_authority="twin"` (ikiz `_flare_law`; eg yokken taban kazanımlar/tek-atımlık rearm), opt-in `gain_schedule` (TECS `_tecs_law` + en yakın nokta kazançları). Üçü de yokken `step` bayt-eşit eski yol (referans fixture + `controller_head` karşılaştırması); geçersiz alanlar sessiz düşer; ek alanlar `PX4Twin._extra` ile kayıpsız tur.
- **A3 — iki noktalı birlikte tasarım (`airframe/codesign.py`):** `propose_airframe(aircraft_def, *, genes, max_step=0.10)` → `{ok, aircraft_def, predicted, constraints, reasons, opti, timing_s, codesign_version="w12_codesign/1.0"}`. `asb.Opti` + IPOPT + gerçek AeroBuildup/LiftingLine (52 çağrı/çağrı); iki nokta: seyir 22 000 ft / 450 kt + yaklaşma 1500 ft; amaç `fuel_per_nm_kg = TSFC·D·1852/V`; kısıtlar: SM [0,02–0,40], yaklaşma hızı/CL, kök eğilme momenti, kanat yüklemesi, kumanda yetkisi, trim, limit kutusu, kütle bütçesi, W11 `screen_definition`; kutu sınırında `box_boundary` + `"kisit eksik: ..."` uyarısı engel değil; adım sınırı b/S ±%10 (`max_step` ile ölçekli), 10 gen anahtarı (`wingspan_m, wing_area_m2, sweep_deg, taper, tip_twist_deg, camber, thickness, tail_volume_ratio, cg_fraction, control_surface_scale`), bilinmeyen anahtar `ok=False/aircraft_def=None`. Kütle bütçesi tanıma yazılır (`mass.empty_kg == estimate_mass_budget(new_def).empty_kg`, fark **%0,000** ≤ %2; S9 büyüme örneğinde boş kütle 6399,27→6504,19 kg); sıcak çağrı 2,4–3,0 s (ilk çağrı ~14–15 s aerosandbox import); deterministik.
- **A4 — seçim kuralı (`orchestrator/selection_w12.py`, `orchestrator/selection.py` additive re-export):** `SCORE_VERSION="w12-v1"`; `evaluate_promotion(candidate_rows, incumbent_rows, *, candidate_meta=None, incumbent_meta=None, n_flights=None, max_pairs=None, bootstrap_seed, bootstrap_samples=2000, confidence=0.95)` → `decision` (`promoted`/`held`/`need_more`), `next_n` (250/500/None), `flights_needed`, `veto_reasons`, yakıt çifti deltası + %95 bootstrap GA, `n_pairs`, `pareto`, `safety`, `score_version`, `reasons`. Güvenlik vetoları (sert, sabit sıra): `crash_artisi`, `hard_landing_artisi`, `inis_g_ihlali` (p90=2. en yüksek; >3,0 ya da şampiyonun üstünde; `max_g` yedeği), `temas_hizi_hatasi` (medyan |hata| >15 kt ya da temas oranı düşüşü), `hiz_takibi_yetersiz` (medyan >1,10× şampiyon ya da >25 kt). Yakıt çifti yalnız iki taraf `full_success` + geçerli yakıt + mesafe ±%2. Pareto: yakıt, boş kütle, opsiyonel iniş mesafesi (satırlarda pozitifse 3 ölçüt, yoksa 2). Kademe: GA üst < 0 & n ≥ 250 → `promoted`; belirsiz & n < 250 → `need_more`/250; belirsiz & 250 ≤ n < 500 → `need_more`/500; n ≥ 500 belirsiz → `held`. `score_version_of` / `ensure_compatible_score_version` eski-yeni skor karışmasını engeller. W10 akışı değişmedi. Sentetik MC (100 tekrar): aynı aday **%2** terfi (≤ %5), %5 iyi yakıt **%96** seçilir (≥ %80), yavaş aday **%100 held**, n=40 **%100 need_more/250**.

### Changed
- **A5 — sözleşmeler (`contracts/`, additive minor):** `flight_summary` **1.2.0 → 1.3.0** (8 yeni opsiyonel nullable sayı alanı: `fuel_used_kg, distance_nm, fuel_per_nm_kg, td_speed_error_kt, speed_track_rms_kt, alt_track_rms_ft, control_saturation_frac, landing_distance_m`; `required` değişmedi); `scenario` **1.2.0 → 1.3.0** (`wind.turbulence` opsiyonel kapalı blok: `model` enum `["dryden"]` varsayılan, `intensity` ≥ 0 zorunlu, `seed` tam sayı ≥ 0 opsiyonel); `contracts/versions.json`, `contracts/README.md`. Yeni testler: `tests/test_schema_flight_summary_v130.py`, `tests/test_schema_scenario_v130.py`; `test_contract_compat.py` 1.3.0 additive denetimleri. Kırılan sürüm pinleri: `test_schema_v110.py::test_version_is_1_3_0` (eski `..._1_2_0`), `test_schema_scenario_v120.py` x-version/versions.json 1.3.0, `test_schema_v120.py` x-version 1.3.0, `test_contract_compat.py::test_scenario_v120_is_additive_and_optional` (sürüm iddiası 1.3.0'a taşındı).
- **A5 — `scripts/baseline_gate.py`:** `--autopilot {default,synthesized}` + `--synth-seed` (varsayılan 0); JSON üst düzey `autopilot`, `synth_seed`, `synthesis`; gate özetine `per_seed[].td_speed_error_abs_median_kt`, `td_speed_error_kt_n` ve üst düzey `td_speed_error_abs_median_kt`; uçuş kayıtlarına `td_speed_error_kt`. `scripts/README.md`, `tests/test_baseline_gate.py`.
- **A5 — yeni testler:** `tests/test_w12_d2_summary_fields.py`, `test_w12_d2_linear.py`, `test_w12_d2_segments.py`, `test_w12_d2_dryden.py`, `test_w12_d2_synthesis.py`, `test_w12_d2_controller.py`, `test_w12_d2_selection.py`, `test_w12_d2_codesign.py` (ağır gerçek sentez `@slow @sim`).
- **KAPI 2 ölçümü (`artifacts/w12_gate2/`, ayrıntı `docs/w12_d2_raporu.md`):** lineer 6/6 ok en büyük fark %6,75 (≤ %10); sentez sağlam taban 38/40, medyan |temas hızı hatası| 3,44 kt; 18,6 m kanat 19/20 (taban otopilot 8/20), medyan |hata| 8,21 kt; gövde önerisi kütle farkı %0,000; seçim MC aynı aday %2 / %5 iyi %96 / yavaş %100 held; uçuş hızı tek uçuş 1,80×, 40 uçuş kapısı 1,62×, outcome etiketleri 40/40 aynı → **KISMİ** (hedef 2× karşılanmadı).
- **Doğrulama:** `ruff check .` temiz; hedefli set 568 passed (1 deselected slow) 82,3 sn; slow sentez testi 1 passed 110,6 sn; tam paket **2003 passed** (411,04 sn = 6 dk 51 sn; D1: 1750 passed, +253 test; 0 kırık/0 atlama). Ayrıntı: `docs/w12_d2_raporu.md` §4–§5.

## [Unreleased] — W12 D1 (2026-12-23, taban onarımı; KAPI 1: GEÇTİ — 2 motorlu taban 36/40 < 38/40 → plan §5 D1 fallback'i: varsayılan tanım geçici `count=1` → 39/40, süreklilik farkı 1, simetri %0,0000, statik itki 0,9999)
- **Koordinatör — KAPI 1 fallback (`airframe/definition.py::default_aircraft_definition`, `orchestrator/run0.py`, `scripts/baseline_gate.py`):** iki motorlu taban 36/40 (< 38/40) kaldı → varsayılan tanım geçici olarak `engine.count=1` (`max_thrust_n=76000 N`; `DEFAULT_ENGINE_COUNT_OVERRIDE=1`). Donmuş `AircraftDefinition.example()` (2 motor) ve `contracts/examples/*` değişmedi; `run0` varsayılan taban çağrıları ve `baseline_gate --aircraft example` fallback'i kullanır. `--aircraft example_two_engine` (alias `example2`) iki motorlu sözleşme örneğini ölçer; `symmetry`/`static-thrust` kipleri iki motorlu itkiyi ölçtüğünden `--aircraft example` verildiğinde otomatik `example_two_engine` kullanılır. Fallback ölçümü: **39/40** (%97,5; tohum 44: 19 full + 1 partial `no_touchdown_float`; tohum 145: 20/20), 450↔449 farkı 1, iki motor itki farkı %0,0000, statik itki 151,98/152,00 kN = 0,9999; `--mode all` 65,8 sn, çıkış 0. PR adımı 8/8. İki motorlu taban açık iş (D2'de yeniden sınanacak).

### Added
- **A5 — KAPI 1 taban kapısı (`scripts/baseline_gate.py`):** `--mode gate` (varsayılan: tohum 44 + 145 × `--count` = 40 gerçek JSBSim uçuşu; `AircraftDefinition.example()` 2×76000 N + `DEFAULT_AUTOPILOT_DEF`, `use_twin_commands=True`; `ProcessPoolExecutor` + `worker_entry`, ön ısıtılmış varyant, varsayılan işçi `min(max(1, cpu−4), uçuş sayısı)`; `--workers/--seeds/--count/--min-full/--json/--aircraft`), `--mode continuity` (seyir 450 vs 449 kt aynı 20 senaryo; fark = `(outcome, failure_reasons)`; eşik ≤1; `diffs/diff_count/passed`), `--mode symmetry` (gaz 0.5 fan-out, 2 s; iki motor itki farkı < %1), `--mode static-thrust` (statik tam gaz, toplam itki tanımın ±%3'ü), `--mode all` (dördü tek JSON; herhangi biri başarısızsa çıkış 1; 0/1/2). JSON: tohum başına `full/partial/failure/full_rate/outcomes/failure_reasons/touchdown_speed_kt_median/max_g` + toplam + `elapsed_s/workers/generated_at`. `tests/test_baseline_gate.py`.
- **A5 — CI `sim-flight-gate` işi (`.github/workflows/ci.yml`):** `[sim]` kurulu ayrı iş (Python 3.12, `pip install -e ".[dev,sim]"`); her PR'da 8 uçuş (`--count 4 --seeds 44,145 --min-full 7`; ölçüm 8/8), PR dışı (push main / workflow_dispatch / release) 40 uçuş (`--min-full 38`); `release: [published]` tetikleyicisi; mevcut `test` işi (fresh-clone jsbsim'siz) değişmedi.
- **A5 — sözleşme `scenario` 1.2.0 (geriye-uyumlu):** `failure.engine_scope` opsiyonel enum `["single","all"]` (varsayılan `"single"` = tek motor kaybı; `"all"` = eski toplam itki kaybı); `contracts/versions.json` (`current 1.2.0`, `min_accepted 1.0.0`), `contracts/README.md`; `tests/test_schema_scenario_v120.py`, `test_contract_compat.py::test_scenario_v120_is_additive_and_optional`, `test_schema_v110.py::test_version_is_1_2_0`. `flight_summary` yeni alanları D2'ye bırakıldı.
- **A5 — yeni testler:** `tests/test_w12_d1_autopilot.py` (tek kural, 450↔449, ofset/taban/kıskaç, stall tabanı, rampa/gaz/speedbrake, diğer fazlar), `tests/test_w12_d1_multimotor.py` (motor başlatma, gaz fan-out, arıza kapsamı single/all/geçersiz, `_resolve_engine_count`, `_engine_patch_blocker` toplam bant, `@sim` gerçek uçuşta itki simetrisi), `tests/test_w12_d1_engine_patch.py` (generated example/tandem `applied`, conventional/flying_wing bant dışı stok kopya, spool/sfc 5 etiket, bozulma kanıtları, legacy eşleşme, `@sim` statik itki 152 kN ±%3), `tests/test_baseline_gate.py`.

### Changed
- **A1 — S1 iki motor (`runner_jsbsim/flight.py`, `scenarios/failure_profile.py`):** `_resolve_engine_count` (manifest `propulsion.count` → tanım `engine.count` → FDM → 1); tüm motorlara `set-running=1`; ortak `_write`'ta gaz fan-out'u (skaler + `[0]`, `i≥1` `min(2×komut, 2.0)`); motor arızası çok motorluda varsayılan tek motor kaybı (`engine_scope="single"`), `all` eski toplam kayıp, geçersiz değer `ValueError`; `_engine_patch_blocker` toplam itki bandı; `ap.thr_cap` kalan toplam kapasite. A1 ek düzeltmesi: generated `variant_cache.engine_patch_requested/applied/skip_reason` alanları generated `engine_patch` bloğundan doldurulur; entry `engine_patch=False` + `engine_patch_skip_reason` legacy ile aynı.
- **A2 — S2 yaklaşma hızı (`px4_twin/controller.py`):** `_profile_speed_bound` kaldırıldı; tek kural `fw_approach_speed_kt + (profil faz-4 − 180)`, taban 140 kt (yalnız `limits.stall_speed_kt/v_stall_kt` ile `max(1.30×Vs, 90)`), kıskaç [90, 200]; varsayılan profil 150 kt (değişmedi); 450↔449 aynı hedef (A2 ölçümü 6 senaryoda 3/6 → 0/6). Pinler: `test_w10_flight.py` (160→140, 180→150, 123→140, ref 124.0/122.0, gaz 0.5/0.08, speedbrake 1.0/0.7, sim testi 160/180 + 450/449 süreklilik), `test_control_w9.py` (120.25/140.0/122.0).
- **A3 — itki ölçekleme (`airframe/xml_export.py`, `airframe/aircraft_xml.py`):** `engine_patch_blocker` tek kaynak (turbofan + toplam itki bandı + spool/sfc), `_verify_engine_patch` thrust_scale/bypassratio; generated XML motor dosyasını yamalar (`applied/skip_reason/engine_type`, `engine_patch` rapor bloğu, `verify_generated_variant` motor kanıtı; bant dışında stok bayt-eşit kopya); FCS `throttle_gain` 1.0 → 2.0 (0.5 = askerî güç, 1.0 = tam art-yakıcı). A3 ölçümü: legacy + generated example statik 151.98 kN = 152 kN'ın %99.986'sı, motor farkı %0; 8 aileden yalnız tandem/boxwing bant içi.
- **A5 — kırılan pinler (gerekçeli):** `test_flight_variant.py` (example 2×76000 bant içi `engine_patch=True` + tek motor 76000 bant dışı ayrı test), `test_w11_integration.py` (legacy example `engine_patch=True`; generated conventional/flying_wing `applied False/identity True/skip_reason` + entry alanları), `test_flight_wiring.py::test_import_chain_stays_jsbsim_free` (motor yaması jsbsim paket dizinini import ettiğinden temiz-import pini taze alt süreçte, sıra-bağımsız), `test_schema_v110.py` sürüm pini. Ayrıntı: `docs/w12_d1_raporu.md` §4.
- **KAPI 1 ölçümü (`artifacts/w12_gate1/gate1.json`, `--mode all`, 66.48 sn; iki ardışık koşu aynı sonuç):** taban **36/40 tam** (tohum 44: 18 full + 1 partial `no_touchdown_float` + 1 failure `hard_landing`; tohum 145: 18 full + 2 partial `goaround_abort` + `no_touchdown_float`) → **eşik 38/40 altı, KALDI**; 450↔449 farkı **1** (m44-000013 450'de `hard_landing`, 449'da `full_success`; eşik ≤1 → geçti); motor itki farkı **%0.0000** (< %1 → geçti); statik itki **151 978.55 N / 152 000 N = %99.986** (±%3 → geçti). Plan §5 D1 gereği geçici `count=1` kararı koordinatördür (A5 uygulamadı); tanı: 2 `no_touchdown_float` (temas eşiği 5.6 ft'in 0.1–0.13 ft üstünde hover), 1 sınırda `hard_landing` (`max_g_land` 3.3037), 1 kalkışta tek motor kaybı → 12.5 km sapma → `goaround_abort`.
- **Doğrulama:** `ruff check .` temiz; hedefli set **303 passed** + 3 sim passed; tam paket **1750 passed** (384.02 sn, 0 kırık/0 atlama); ayrıntı `docs/w12_d1_raporu.md` §5.

## [0.17.0] - 2026-12-22 (W9 — 5 ajanlı düzeltme dalgası, 30 epokluk W9b koşusu, 3B uçak görünümü)

### Added
- **B1 — tanım-bazlı Tier-1 JSBSim varyantı (`runner_jsbsim/flight.py`, `runner.py`, `engine/worker.py`):** `aircraft_def` verilince `export_f16_variant` (aero scaling + motor yaması + kütle/CG + gear height) def-hash'li atomik önbellekten (`artifacts/w6_variants`, `EVO_VARIANT_CACHE`) yüklenir; `aircraft_def=None` → stok `f16` + `reset00` bayt-bayt; varyantta boş ağırlık JSBSim `inertia/weight-lbs`'ten okunur, yakıt senaryo `mass_kg`'a tamamlanır; `Tier1Runner.run`/`run_flight`/`worker_entry` (8. argüman)/`_PersistentPoolRunner`/`_process_group` `aircraft_def` iletir; export hatası stok f16'ya düşmez (açık hata). `tests/test_flight_variant.py` (21 test).
- **B2 — boost adımı + çeşitlilik + canlı aksiyonlar + gradyan + morf (`metrics/strategy.py`, `px4_twin/evolve.py`, `scenarios/mission.py`, `airframe/evolve.py`, `orchestrator/run0.py`):** `AdaptiveActions.step_scale = boost` (ağırlık normalizasyonu boost'u iptal etmez; apply katmanları `step_scale` bant [0,25–4], tavan ±%40); durgunlukta deterministik yön-çevirme; 6 canlı kazanç (`controller._gain`: `fw_roll_rate_kp`, `fw_roll_head_kp`, `fw_yaw_rate_kp`, `fw_throttle_kp`, `fw_pitch_vs_kp`, `fw_approach_speed_kt`); `wing.area` + `wing.structural_margin` → `optimize_wing` gradyan bacağı (`fate=applied_gradient`, `actions_gradient`, `airframe_changed_fields`); `evolve_generation` `morph_step` çağırır, `aircraft_def`'i `Tier1Runner.run`/`run_flight`'a geçirir. `test_boost_steps` (27) + `test_live_actions` (8).
- **B3 — eşleştirilmiş seçim + sağlam G + skor dengesi + dedup (`orchestrator/selection.py`, `multigen.py`, `cli.py`):** `paired=True` (şampiyon her turda adayla aynı seed havuzunda; `incumbent_eval/` ayrı kök; `--no-paired`); `robust_max_g` = üst-2 ortalaması (`max_g_robust`); G ağırlığı 0,3→0,2, tailstrike cezası yalnız `rate>0`; aynı tanım tekrarında uçuşsuz `held` + `duplicate_of`. `test_selection_w9` (10), `test_multigen` 21, `test_cli` 13.
- **B4 — A5 yaklaşma-hız yasası + `sensor_noise` süzgeci (`px4_twin/controller.py`):** `_VC_LAW_ENABLED=True` (pitch = glide yolu; gaz PI rampalı `fw_approach_speed_kt` referansı, 140 kt taban; speedbrake durağan hedef +15 kt; kapı-altı pitch-down ve bleed kalktı); gürültü-farkındalıklı rate ön-süzgeci (temiz uçuşta kapalı; τ=0,35 s). W7-90: 82 full / 5 partial / 3 fail, >3 g 14→1; `sensor_noise` 18: 13→0 (>3 g). `test_control_w9` (16).
- **B5 — morfoloji geri beslemesi (`airframe/definition.py`, `xml_export.py`, `morphology.py`, `mesh_export.py`):** `AircraftDefinition.morph_genes` (opsiyonel, şema dosyaları değişmedi); deterministik `morph_step(definition, *, budget=6, proposal="auto")`; `_patch_aero_scaling` morph deltaları (NeuralFoil ΔCD0/ΔCL0/ΔCLmax + VLM CLα/Δα0/Δk/α-ekseni kayması); mesh'te taper/burulma (`None` iken eski sha256 bayt-bayt). `test_morph_feedback` (28).
- **W9 düzeltmeleri (`c6c88f5`):** iniş ek süresi (`LANDING_GRACE_S=30 sn`, `LANDING_GRACE_MAX_AGL_FT=500 ft`, `_landing_grace_active`; gen0 varyantı 6/20→15/20 full, stok 19/20 değişmedi); keşif rotasyonu (`exploration_actions(slot)`: 6 canlı hedef, yön+ağırlık döngüsü, 36 slot; `multigen` her turda `exploration_round = nesil − 2`); morf öneri döngüsü (`proposal="planform"|"airfoil"|"auto"`, `MORPH_PROPOSAL_CYCLE=("planform","planform","auto")`, morf turu = `nesil − 1`). `tests/test_w9_fixes.py` (12).
- **3B uçak görünümü (`timelapse/mesh3d.py`, `timelapse/build.py`, `2fde706`):** timelapse mesh paneli düz tel kafes yerine gölgeli 3B yazılım renderer'ı: `derive_surface(mesh)` (gövde/kanat/stabilize/kanopi/nozzle; `wing.stations` + `morph_genes`; mesh JSON değişmez), perspektif + ressam sıralaması + arka yüz eleme + Lambert/speküler, sürükle-döndür + tekerlek zoom + otomatik turntable, önceki nesil hayaleti, SVG yedeği. `tests/test_timelapse_mesh3d.py` (8).

### Changed
- **W9b — 30 epokluk evrim koşusu (2026-12-22, `artifacts/w9b_chain`):** 30/30 tamam, 0 hata, 52,0 dk (ort 104,0 sn/epok); **30/30 benzersiz tanım, 0 tekrar**; **gen_002 promoted** (%90 full, eşleştirilmiş skor 0,5063→0,5617) — taban gen_000 %75 full (p99 3,153, sağlam 2,810); şampiyon `morph_genes` taper 0,9 / twist −1,2° + gradyan kanat (açıklık 14,0 m, alan 29,65 m²) + `fw_throttle_kp` 0,48, `fw_approach_speed_kt` 123, `fw_yaw_rate_kp` 0,535; gradyan bacağı 6 nesilde canlı; keşif 6 hedefin tümünü denedi; 28 aday şampiyonu geçemedi (plateau), `--no-early-stop` ile 30/30. HTML: `artifacts/preview_w9b/index.html` (30 nesil, yeni 3B görünüm). Ayrıntı: `docs/w9_evolution_report.md`.
- **Test 720 → 865**, `ruff check .` temiz; sözleşme şemaları değişmedi; sürüm 0.17.0 (`pyproject.toml`, `CITATION.cff`).

### Fixed
- W8 analizinin 10 mantık hatası (boost etkisizliği, tekrar eden aday, CRN yokluğu, `max_g_p99` = maksimum, G'nin başarıyı bastırması, kopuk airframe döngüsü, dar aksiyon uzayı, kaçınılmaz plateau, yanıltıcı skipped, stok f16) kapatıldı; W9 ilk koşusunun iki kök nedeni (760 sn sabit görev sonu, camber morf adımı) düzeltildi.

## [0.19.0] - 2026-12-23 (W11 — fütüristik formlar için fizik: genom v2, tam uçak AeroBuildup, gerçek JSBSim XML, kütle bütçesi, screen_definition, 8 aile)

### Added
- **Genom v2 / `aircraft_def` 1.2.0 (W11-CONTRACTS):** additive kök bloklar `topology` (`layout`: conventional, flying_wing, canard, tandem, v_tail, bwb, boxwing, lifting_body), `control_surfaces[]` (`name/kind/surface/side/span_frac/chord_frac/deflection_max_deg/mix`), `morphing`, `mass_balance`; `planform.stations[].airfoil` string | naca4 | kulfan CST 8+8, `planform.winglet`; `tails` + `arm_m/sweep_deg/dihedral_deg/taper/thickness_ratio/fin_cant_deg`; `fuselage.sections` (2–16); `propulsion.units[].vector_deg/name`. `contracts/versions.json` + `contracts/README.md`; `definition.py` tipli alanlar + kayıpsız tur; `LimitBox.tail_volume_ratio` (0.0, 1.2). `contracts/examples/*` donmuş.
- **Tam uçak aero (`airframe/aero_model.py`, `airframe/kulfan.py`, W11-AERO):** `estimate_aircraft_aero` — `AeroBuildup.run_with_stability_derivatives` (Fuselage + çok istasyonlu Wing/WingXSec + winglet + kuyruk/canard + `ControlSurface`), `KulfanAirfoil` (CST 8+8: `KULFAN_CAMBERED_2`, `KULFAN_SYMMETRIC_12`), `LiftingLine` CLmax/stall, `VortexLatticeMethod` çapraz kontrol; `stability/control/grid/reference/timing_s/warnings`; `lru_cache`; ısınmış 0.45–0.60 s (`with_grid=False`), 0.72–0.91 s (tam), önbellek 0.0003 s.
- **Kütle/atalet bütçesi (`airframe/mass_budget.py`, W11-MASS):** `estimate_mass_budget`, `mass_balance_block`, `wetted_area`; AeroSandbox `MassProperties` + `mass_properties_of_rectangular_prism`/`ellipsoid` + paralel eksen; kanat `62·(AR/4)^0.35·(0.12/t)^0.5` kg/m², gövde 22 kg/m², motor itki/75–55–20 N/kg; 0.1 ms.
- **FCS mixer + gerçek JSBSim XML (`airframe/fcs_mixer.py`, `airframe/aircraft_xml.py`, W11-XML):** 5 mixer türü (conventional, tailless_elevon, canard_elevon, ruddervator, tvc); `export_jsbsim_aircraft` stok şablondan bağımsız tam `fdm_config` (metrics, mass_balance, ground_reactions, propulsion, sade flight_control, 6 eksen aerodynamics α×δe/β/p-q-r/kontrol türevleri), `reset_<ad>.xml`, motor kopyası, deterministik; `xml_export.export_jsbsim_xml` delegasyonu + `verify_variant` generated dalı; 8 düzen JSBSim'de yüklendi + 5 s açık döngü doğrulandı (`inertia/weight-lbs` Δ=0, CL tablosu birebir). **Not:** stok F100 itkisi olduğu gibi kopyalanır (motor ölçeklemesi W12 D1).
- **`screen_definition` (`airframe/screening.py`, W11-SCREEN):** uçurmadan doğrulama kapısı — şema, limit kutusu, kütle (dolu ≤ MTOW, kanat yüklemesi 80–650, T/W ≥ 0.18), trim (|δe| ≤ 0.85·δe_max, L/D ≥ 5), statik marj [0.02, 0.40], kontrol otoritesi (elevator/yaw/roll ≥ 25 °/s), doğrusallaştırılmış modlar (SP, phugoid, holland roll, spiral); 0.538 s sıcak; Türkçe neden kodları.
- **Aileler (`airframe/families.py`, W11-FAMILIES):** 8 preset (conventional, flying_wing, v_tail, canard + tandem, bwb, boxwing, lifting_body) — hepsi şema + kutu + ekran geçer (SM 0.052–0.333; flying_wing Kulfan `kulfan_cambered_2`, elevon; v_tail ruddervator; canard canard_elevon); `family_definition`, `list_families`, `next_family`.
- **Entegrasyon (W11-EVOL):** `prepare_aircraft_variant` `topology` varsa üretilmiş varyant yolu (`variant_cache_key(export_kind=)`, legacy anahtar bayt-eşit); `run_generation(..., screen=None)` ekran kapısı + `screening.json` + uçuşsuz `screened_out` özeti + `GEN_SCREENED`; `multigen`: `layout` parametresi (gen_000 `family_definition`), `screened_out` aday → uçuşsuz held (`veto_reasons=["screen_reddi"]`), state/rapor `layout`; CLI `run-gens --layout`; `morphology`: `V2_MORPH_PROPOSAL_CYCLE`, `morph_proposal_for_round_v2`, `morph_step(proposal="topology")` aile değişimi (`family_switch`), legacy davranış birebir.

### Changed
- `airframe/xml_export.py` (yalnız `export_jsbsim_xml` + `verify_variant` generated dalı), `airframe/morphology.py`, `runner_jsbsim/flight.py`, `orchestrator/{run0,multigen,cli,state}.py`.
- Testler: yeni `test_schema_aircraft_v120.py` (247), `test_w11_aero_model.py` (66), `test_w11_mass_budget.py` (14), `test_w11_fcs_mixer.py` (27), `test_w11_aircraft_xml.py` (25), `test_w11_screening.py` (18), `test_w11_families.py` (67), `test_w11_integration.py` (23); `tests/data/aircraft_def_v120_sample.json`; `test_schema_aircraft_v110.py` 3 pin + `test_contract_compat.py`.
- **Sürüm:** 0.18.0 → **0.19.0**; tag `v0.19.0`.

## [0.18.0] - 2026-12-23 (W10 - 10 ajanlı analizin 8 ajanla uygulanması: ölçüm/seçim dürüstlüğü, tam otopilot genomu, iki yönlü morf + span cezası, fizik bağlantıları, sözleşme v1.1.0, 500 epok ölçekleme)

### Added
- **Seçim/karar (W10-SEL, `orchestrator/selection.py`):** yeni skor `(1,0·tam + 0,25·yarı + 0,20·G_içerik + 0,10·TS_içerik)/1,55` (sabit payda; G cezası yalnız g > 3,0'da: 3<g<4 → −(g−3), ≥4 → −1; tailstrike −min(1, 10·rate) doğrusal 0–2/20); G anahtarı önceliği `max_g_land_p90` → `max_g_robust` → `max_g_p99`; `second_highest`, `paired_outcome_stats` (b/c/SE/McNemar kesin p), `classify_promotion` (promoted/held/gray), `decide_promotion(se=, veto_reasons=)`.
- **Çok-nesilli sürücü (W10-MULTI, `orchestrator/multigen.py`, `cli.py`, yeni `chain_state.py`):** `max_g_land_p90`/`maneuver_g90`; 4 veto (`hard_landing_artisi`, `crash_artisi`, `inis_g_ihlali`, `tam_basari_dususu`); **gri bölge onayı** (2 ek bağımsız onay havuzu, birleşik SE); `--resume` + `run_state.json` (atomik, her epok; sha doğrulamalı), `--init-from`, `--max-minutes 0` (sınırsız) + dry-run uyarıları, `--cruise-speedup`; **slim paired** (`write_telemetry=False, write_snapshot=False`); artımlı defter; epok log satırı + `progress.json`; `status --root` zincir özeti/ETA; PROMOTE sonrası out-of-sample `audit_score`; şampiyon zinciri skorlarıyla stagnant; `morph_attempt` sayacı; **gövde parmak izi dedup** (`duplicate_airframe_of`).
- **Otopilot genomu 6 → 25 kazanç (W10-GAINS, `px4_twin/evolve.py`, `metrics/actions.py`, `metrics/strategy.py`):** 19 yeni canlı kazanç hedefi (pitch_alt/att/rate, roll_att kp/ki, heading ki, xtk kp/ki/kd, yaw_head kp, yaw_rate ki, throttle ki, steer kp/kd/ki/kcross/kcross_ki, speedbrake kp); `GainTargetSpec{mode,min_value,max_value}`; `fw_pitch_att_ki`/`fw_yaw_rate_ki` additive (±0,02×w×step_scale); `fw_approach_speed_kt` taban 140 kt (kırpma/skip); blok zaten varsa skip; `flare.speed_law_block` önerilerden çıkarıldı; zıt etkin hedef çifti (`approach.speed_margin_kt` ↔ `profile.approach_speed`) elenir; **keşif havuzu 6→22 hedef**, `splitmix64` tohumlu karışımla periyotsuz rotasyon (36-slot periyodu kırıldı); `coverage_table` 57 satır.
- **Morf + gradyan + run0 API (W10-EVOL, `airframe/morphology.py`, `evolve.py`, `optimizer.py`, `limit_box.py`, `orchestrator/run0.py`):** `morph_step` iki yönlü + kademeli adaylar (±taper 0,10, ±twist 1,2°, ±camber 0,01, ±thickness 0,01, ±camber_pos 0,05), kutular taper 0,30–1,0 / twist −6…+2° / m 0–0,08 / p 0,20–0,60 / t 0,06–0,16, `budget` 10 (ilk adım pinleri korundu); `wing.sweep` hedefi; **span-bending cezası** `mass_ratio=(S/S_ref)·(b/b_ref)^2,5` + `wingspan` üst sınırı **14→20 m** (gerçek VLM: b=18,6 m, J 0,0605→0,0296); `run_generation(..., scenarios=None, write_telemetry=True, write_snapshot=True, cruise_speedup=1.0)`; `evolve_generation(..., morph_round=None, cruise_speedup=1.0)`.
- **Uçuş/ölçüm/kontrol/görev (W10-CORE, `runner_jsbsim/flight.py`, `runner.py`, `px4_twin/controller.py`, `scenarios/mission.py`):** özet alanları `max_g_flight`, `max_g_land` (120 Hz `land_nz`), `crash_cause`, `infra_failure`/`infra_error`; özet `max_g = max(100 Hz, max_g_land)`; `worker_entry` senaryo başına `try/except` + bir kez retry → düşen uçuş `infra_failure: true` (chunk'ın kalanı koşar); **profil bağlama** (`scenario["phases"]` → `PX4Twin`/`_BaselineAutopilot` faz hedefleri; profil YAKLASMA hızı değişmişse faz 4/5 hedefi odur, 140 kt tabanı uygulanmaz — ölçüm: 160 kt → hard_landing G 4,65; 180 kt → full G 1,92); hover grace LPF'li `hdot < +1,0 ft/s`;flare hdot LPF τ=0,15 s; opsiyonel `fw_flare_pitch_kp/hdot_gain/sink_fps/engage_agl_ft`; senaryo kütlesi **[7760,78, 12275,84] kg**; go-around 60→**20 s** ve G-sınırlı çekiliş; `DEFAULT_AUTOPILOT_DEF["gains"] = dict(DEFAULT_GAINS)` (29 anahtar, tek kaynak); `PX4Twin` bilinmeyen üst düzey alanları (`gain_schedule`, `limits`, `fcs_blocks`, `architecture`, keyfi) `_extra`'da korur.
- **Fizik (W10-PHYS, `airframe/xml_export.py`):** **atalet tensörü** geometri+kütleden (`Ixx∝m·r²`, `Iyy=Izz∝m`, `Ixz∝m·r`; ankrajda no-op; `example()` ixx 9496→7693, iyy 55814→45216, izz 63100→51119, ixz −982→−795,5); **aero scaling 6→25 tablo** (kalan 19 α-eksenli tablo α ölçek+kayma ile; `Δcm0` `CmDh`'ye ofset; `ΔCLmax` yalnız manifestte; `kept` 35→16); **`control_surface_scale` + `tail_volume_ratio`** türev tablolarına ve `metrics/htailarea|vtailarea`'ya bağlandı (varsayılanda no-op, `ratio=0` tailless); motor `count` semantiği (toplam bant `count·N/129000`, motor-başı ölçek, engine/thruster klonu) xml katmanında.
- **Sözleşme v1.1.0 + kayıpsız tur (W10-CONTRACTS, `contracts/**`, `airframe/definition.py`, `pyproject.toml`):** `aircraft_def` 1.1.0 (`morph_genes` bloklu, `tail_volume_ratio: minimum 0`, opsiyonel `planform`/`tails`/`propulsion`/`fuselage`, opsiyonel `engine.spool_tau_s`/`sfc_scale`); `autopilot_def` 1.1.0 (`gain_schedule`, `limits`, `fcs_blocks`, `architecture`); `contracts/versions.json`, `test_contract_compat.py`, `test_schema_aircraft_v110.py`, `test_schema_autopilot_v110.py`, `tests/data/*_v110_sample.json`; `contracts/README.md`; `definition.to_dict/from_dict` kayıpsız (spool/sfc, yeni bloklar, `extra`); pytest marker'ları (`slow/sim/http/golden`).
- **Timelapse 500 epok ölçekleme (W10-UI-SCALE, `timelapse/build.py`):** `--from-chain <kök>`, `--step N`, `--compact`/`--no-compact` (`surf_ref`/`flight_ref` tekilleştirme; N>60'ta otomatik), `--max-full-gens K` (çapa + hafif nesiller), `--fast`; **akışlı JSONL seyreltme** (287–338 → 45 ms/nesil); 30 nesil `--compact` 1,72→1,02 MB; sentetik 500 nesil `--compact --max-full-gens 24 --fast` 4,12 MB (~9 s); `_estimate_composite_score` W10 formülüne güncellendi.

### Changed
- **Test:** 877 → **1171** (+294; 9 yeni test dosyası + 20+ güncellenen); `ruff check .` temiz; `px4_twin.verification` 29/29. Koordinatör entegrasyon düzeltmeleri: tailstrike eğimi 20→10 (SEL'in 1/20'de doyan biçimi doğrusallaştırıldı), `test_evolve_generation` 2 pin (`fw_throttle_kp` = `DEFAULT_GAINS` 0,001), timelapse skor tahmini testi, **`infra_failure` dışlama** (`metrics/engine.py::evaluate` + `orchestrator/multigen.py::_measure`: altyapı düşmesi satırları oran/G/veto/paired paydasının dışında; tümü düşmüşse `evaluate` hata verir; yeni `tests/test_w10_infra_exclusion.py` 6 test).
- **Uçtan uca sonda (`artifacts/w10_probe`, 3 nesil × 6 senaryo):** 3/3 tamam, 0 hata, 122,1 sn; slim paired 36,6→19,2 sn; veto (`inis_g_ihlali`, `tam_basari_dususu`), gövde-tekrarı (`duplicate_airframe_of=gen_001`), gradyan bacağı (2,4 + 1,5 sn), `run_state.json`/`progress.json`/`status --root` gerçek koşuda çalıştı.
- **Sürüm:** 0.17.0 → **0.18.0**; tag **v0.18.0**.
- **Ertelenenler (dürüst):** W11 fütüristik fizik (tam uçak `AeroBuildup`+`ControlSurface`+`Fuselage`, gerçek `export_jsbsim_xml`, FCS mixer, kütle/atalet bütçesi, genom v2, `screen_definition`, Kulfan, uçan kanat/V-tail/canard); çok motorlu uçuş (`flight.py::_engine_patch_blocker` toplam bant + `fcs/throttle-cmd-norm[i]`; örnek() uçuşta motor yamasını hâlâ atlar — genel throttle'ın yalnız motor[0]'ı beslediği sondada doğrulandı); `LimitBox.tail_volume_ratio` (0,5–1,2); `conversion.py` yeni bloklar; olay-tabanlı görev çizelgesi, temas hızı/batış kriteriyle outcome, `dive_overspeed`, twin flare devri; `mesh.schema.json`, `flight_summary` v1.3.0, `prune-chain`, telemetri gzip; 500 çip katlama UX'i; yeni taban/fizik/skorla W7-90 & 30 epokluk yeniden koşu.

## [Unreleased]

### Added
- **W8 hazırlığı — 30 epokluk `run-gens`:** `orchestrator.multigen.run_generations(early_stop=True, base_use_twin=True)`; gen_000 varsayılan twin-real (`--base-fallback` eski fallback davranışı), `--no-early-stop` plateau erken duruşunu kapatır (planlanan `--n` nesil koşar; süre bütçesi geçerli); her nesil sonunda `<root>/epoch_times.json` atomik güncellenir (`epochs[].wall_s`, `run_wall_s`, `gradient_wall_s`, `total_wall_s`, `n_planned`, `completed_epochs`) ve zincir sonunda `<root>/run_generations_report.json` yazılır; CLI `Nesil süreleri` satırını basar. `timelapse.build` `epoch_times.json`/rapordan nesil süresini okuyup gömülü `evo-data`'ya `wall_s` olarak ekler; oynatıcı etiketi `Gen 5 · 6/30 · süre 71,2 sn` gösterir (süre yoksa eski davranış). Testler: multigen +4, cli +1, timelapse +4; ruff temiz.

### Changed
- **W8 — 30 epokluk evrim koşusu (2026-12-22, `artifacts/w8_chain`):** 30/30 tamam, 0 hata, 22.4 dk, ort 44.4 sn/epok (min 40.6, max 51.7 sn); adil twin-real taban gen_000 (%90, p99 3,205, skor 0,5443); şampiyon **gen_014** (skor 0,5515, %95, p99 3,240); yalnız gen_014 `promoted`; gen_003 ve gen_008 %100 tam başarı ama G cezasından `held`; plateau `detected=True`; ayrıntı `docs/w8_chain_report.md`; HTML oynatıcı `artifacts/preview_w8/index.html` (30 nesil, süre etiketli; headless Edge ile doğrulandı).

## [0.16.0] - 2026-12-22 (W7 — uçuş kalitesi + UX/güvenlik: kalkış geçişi ve max G, `profile.approach_speed`, 54 UX denetimi hatası + 36 eksik özellik düzeltmesi, zincir 7 aynı-tohum taban koşusu)

### Added
- **Uçuş kalitesi — kalkış geçişi ve G sıçramaları (`px4_twin/controller.py`, `runner_jsbsim/flight.py`):** faz 0 hız PI'ı kapalı (askeri güç rampası; ~22–26 s'de kalkış, t=40'ta ~500–960 ft; açık `speed_fps` override'ı hariç); faz 1 bumpless devir (yerde/`on_ground` → faz 0 rotasyon yasası, <200 ft tırmanış 0,16, 200–600 ft doğrusal harman); faz 0 & AGL<30 ft aileron tavanı 0,10; takım WOW/AGL koruması (`phase < 5`: `gear_cmd = 0.0 if agl > 150 else 1.0`); opsiyonel `gear_up` ikiz anahtarı (`STATE_KEYS` 10 zorunlu anahtar değişmedi) + faz 5 göbek inişi yasası (batış ön-yükü +24 fps, dalış tabanı −0,24 rad); takım yukarı kilitli göbek inişinde 45 ft gear-down flare servosu atlanır; elevator LPF τ=0,08 s. **Sonuç (gerçek uçuş):** temiz demo 4'lüsü max G 4,443/4,028 → **1,748/1,926** (4/4 full); 18'lik sonda 18/18 >3 g → **0/18**; **W7 90 uçuşluk A/B** (aynı 90 senaryo, 5 işçi, `use_twin_commands=True`): tam başarı **%82,2 → %88,9** (74→80), yarı %13,3→%6,7, kaza %2,2 (aynı, 2), **max G p99 5,278 → 4,051**, ortalama 3,421 → 2,294, **>3 g iş 54 → 14** (`/api/compare`: +0,0667 tam başarı, −1,2268 p99). Kalan 14 işin 13'ü `sensor_noise` (gürültü → sonlu-fark rate → elevator/pitch; 3,06–4,05 g), 1'i `cg_shift` hard_landing. Testler: yeni `tests/test_flight_quality.py` 10; `tests/test_flight_wiring.py` `gear_up` opsiyonel anahtarıyla güncel; `px4_twin.verification` 29/29. `_VC_LAW_ENABLED=False` korundu.
- **`profile.approach_speed` eşlemesi (`scenarios/mission.py`):** `PROFILE_APPROACH_SPEED_TARGET` + `APPROACH_SPEED_TARGETS`; `apply_profile_actions` iki hedefi de YAKLAŞMA fazı hızına aynı kuralla uygular (5 kt × ağırlık, [40, 200] kt bandı, `bound`, sıfır harekette `skipped`, istifleme); `airframe/evolve.py` TargetSpec notu + `scenarios/README.md`; `tests/test_mission.py` 22 → 36 (+14).
- **Panel arayüzü yenilendi (`admin/assets.py`, 5 ajanlı UX denetimi F01–F18 + H10/H11/H27–H36/H43–H49):** Kuyruk sunucu taraflı sayfalama + outcome/parti/altyapı (`infra_failure`)/`reuse` filtreleri; parti ilerlemesi (%/ETA, görünür hata/iptal dilimleri, doğru durum rozeti); "Değerlendirmeyi indir ▾" (JSON, Kırılım CSV, filtrelenmiş İşler CSV, Karşılaştırma CSV, Telemetri CSV); iş detayı sağ çekmecesi (zaman çizelgesi, retry/iptal/JSON kopyala/sil, `&job=` derin bağlantısı); **"Kullanıcılar" sekmesi** (admin: ekle/sil/rol/parola sıfırla); denetim çekmecesi (eylem/aktör filtresi, hedefe link, "Tümünü gör"); giriş/oturum UX (parola göster, Caps Lock, `expires_at` geri sayımı, çıkış onayı, token giriş formu, yeniden girişte builder koruması); parti notu + "Bu ayarları yükle" klonu + not düzenleme; toplu seçim + "seçilenleri yeniden dene/iptal et" + `retry-failed status` seçici + onay modalı; Senaryo Listesi doğrulama/yardım/canlı süre tahmini/ağırlık tablosu; CSV şablon/önizleme/öncelik/deneme/tohum/hata raporu; değerlendirme tablosu sayfa boyutu/sıralama/ilk-son sayfa; kırılım/RCA/outcome tıklayınca süzme + terim sözlüğü; etkileşimli telemetri (hover, zoom, pan, legend, resize, tüm sayısal kolonlar); sistem kartı + işçi yapılandırması + kopyalanabilir `--queue` yollu komut + telemetri budama; erişilebilirlik/klavye/kopyalama; `tr-TR` sayı biçimi + Türkçe enum sözlüğü; parti/iş silme + çoklu silme. Hata düzeltmeleri: çift tıklama kilidi (H10), `selectJob` yarışı (H11), parti değişiminde eski detay/yenileme donması (H27), silinmiş partide 404 döngüsü (H28), varsayılan en yeni parti (H29), viewer'da `b-estimate` gizli (H30), oturum bitince yazma kontrolleri gizli + overlay odak tuzağı (H31), hatalı CSV satır listesi (H32), ondalık virgül `0,5; 1,0` + uyarı (H33), `data-opts` önbelleği + tek `loadEval` (H34), Kuyruk sayfalama (H35), ilerleme çubuğu/hata dilimi (H36), bozuk hash (H43), tümü iptal → "iptal" (H44), CSV kendi tohumu (H45), telemetri etiket/mesajları (H46), sıra sayaçları (H47), ARIA/HTML (H48), liste hata durumu (H49). Yeni `tests/test_admin_ui_assets.py` (9 statik test).
- **Panel sunucusu/API/auth sertleştirme + yeni uçlar (`admin/server.py`, `admin/auth.py`, yeni `admin/tls.py`):** H01 (oturum her istekte kullanıcı dosyasından tazelenir; silinen → 401, rol değişimi anında), H07 (katı tamsayı ayrıştırma, 64-bit sınır, `OverflowError` → 400, genel 500 JSON), H08 (`Content-Length` katı; `Transfer-Encoding` reddi; gövde auth/rol sonrası tembel okunur; JSON 4 MB / import 32 MB sınırı), H09 (giriş hız sınırı: kullanıcı 5 / IP 20 hata / 300 sn → 429 + `Retry-After`; başarısız girişler `auth.login_failed` audit'inde; parola ≥8), H11-part (katı bool/seed ≥0/max_attempts 1..1000/priority int64/`def`+`def_key` çakışması → 400), H13 (`create_batch(enqueue=)`), H22 (`RecursionError`/NaN/Infinity/derinlik sınırı), H23 (telemetri 422/413, tek geçiş), H24 (TLS el sıkışması worker thread'de, 10 sn), H25 (`Content-Type: application/json` → 415; `Origin` kontrolü → 403; boş gövde → 400), H26 (import 20 000 satır → 413; `/api/defaults` keşfi `os.walk` + gizli dizin atlama + 5 sn TTL önbelleği), H37 (`/api/audit?action=&actor=`), H38 (`hmac.compare_digest`, `?token=` log maskeleme, HTML'e güvenli kaçış), H39 (users modunda viewer/operator'a yol/autopilot_def gizleme; `run_dir` `runs_root` altında mı), H41 (`HEAD`/`OPTIONS` JSON + `Allow`, 405/500 JSON), H42 (`sqlite3.Error` → rc 2; `session_hours ≤ 720`; `iterations ≤ 5 000 000`; users `version` tam sayı 1). **Yeni uçlar:** `GET/POST /api/users` (admin, users modu; `user.add/remove/set-role/set-password` audit), `GET /api/jobs/<id>/telemetry?format=csv`, `POST /api/batches/<id>/notes` (`batch.notes`), `retry-failed` `status` (`failed|canceled|both`), `/api/jobs` + parti işleri `infra_failure=0|1`/`reused=0|1`, `DELETE /api/jobs/<id>` (admin, terminal; `job.delete`), `GET /api/storage`, `POST /api/telemetry/prune` (admin; `telemetry.prune`), `/api/me.expires_at`. **CLI/araçlar:** `admin.auth set-password`, `rotate-secret`, `--password-stdin`, `list-users --with-last-login [--queue]`, `--file` varsayılanı (`EVO_USERS_FILE`), `--version`; `admin.server --version` + dostu port/izin hatası (`--port` önerisi); `admin/tls.py gen/check` (openssl; yoksa Türkçe hata rc 2; <30 gün bitiş uyarısı). Testler: auth 25, server 40, evaluation 15, sql_eval 11, yeni `test_admin_users_api` 9, `test_admin_security` 21, `test_admin_tls` 10 (131).
- **Kuyruk deposu + panelsiz araçlar (`engine/store.py`, `engine/tools.py`, `engine/__init__.py`):** store sözleşmesi — `create_batch(..., enqueue=False)` yeni işleri aynı transaction'da `canceled` ekler (dönüşte `canceled` alanı), `retry_failed(status=)`, `list_jobs`/`count_jobs(infra_failure, reused)`, `list_audit(actor=)`, `set_batch_notes`, `delete_job` (terminal), `prune_audit`; H02 (reuse `infra_failure`/`error` dışlar), H04 (`fail(retry)` `cancel_requested=0`), H14 (reuse kopyasında `summary.scenario_id` yeni kimlik), H17 (`probability` sonlu ≥0, `cruise_speedup` sonlu >0), H18 (LIKE `ESCAPE`, `limit≥1`/`offset≥0`/`outcome`/`order` doğrulaması), H52 (şema sürümü DDL'den önce doğrulanır; v1/v2→v3 migration öncesi `.bak-<sürüm>-<ts>` yedeği + `migration_note`), iptal edilenlerde `worker_id=NULL`, bozuk JSON dayanıklılığı. **`engine.tools`:** `doctor [--queue] [--runs-root] [--json]` (G01), `workers`, `jobs`, `job cancel|retry`, `batch cancel|retry-failed|delete|notes`, `audit` (listele, `--export .csv/.json`, `--older-than-days --yes`), `backup`, `vacuum`, `set-default-def` (`--dry-run|--yes`, `--json`, audit aktörü `cli`) (G02/G06); `enqueue-*`/`purge`/`prune-telemetry` `--json` (G08); `Hata:` stderr; `older_than_days` sonluluk (H16); `purge` `dir_errors` (H20); `prune-telemetry` `.flight_result.json` kapsamı (H06); `stats` ek alanlar (`infra_failures`, `oldest_pending_age_s`, `avg_max_g`, `avg_wall_s`, `done_last_60s`) + migration satırı (G11); `--version`, `EVO_QUEUE`/`EVO_RUNS_DIR` (G07/G12); `engine/__init__.py`: `__version__`, `env_queue_default()`, `env_runs_default()`. Testler: yeni `tests/test_store_w7.py` 17, `tests/test_tools_cli.py` 17.
- **Motor işçisi + runner + senaryo partisi (`engine/worker.py`, `runner_jsbsim/runner.py`, `scenarios/batch.py`, `scenarios/models.py`):** H05 (parça koşusunda lease yenileme thread'i, `lease_s/3`), H06 (runner telemetri/flight_result adlarında `safe_name`; worker `.flight_result.json` temizliği; `first` kotası senaryo başına), H12 (`main` `ValueError/TypeError/OSError/sqlite3.Error` → `Hata:` rc 2; `complete/fail/...` kısa backoff'lu `_retry_db`; döngü `db_error`), H15 (`_PersistentPoolRunner` zaman aşımında `terminate()+join()` + taze havuz; `close()` takılı görevde terminate, idempotent), H19 (iptal dizini işçi/parça başına `runs/<batch>/cancel/<worker>-<chunk_seq>-cancel/`), H03 (boş zorunlu CSV hücresi satır hatası, `assert` kaldırıldı), H50 (CSV kaçış simetrisi: `'`+formül ve çok tırnaklı biçimler; `label`/`notes` `.strip()` kaldırıldı; H40 `scenario_id` kaçışı), H51/G09 (CLI hata/çıkış kodu: `Hata:` rc 2, `--check` rc 1, `--out` uyarısı; `--weighted` takma adı; `--mode/--seed/--max-rows` help), H53 (`Wind`/`Failure`/`Scenario`: sonluluk, `profile` enum, `seed ≥ 0` tam sayı, `scenario_id` deseni), H54 (worker argüman doğrulamaları; Ctrl+C → rc 130); G03 (`--progress-interval`, `--log-file`, `--stop-file` → `reason="stopped"`); G17 (`--smoke-gen` anlamlı: count 3/seed 42/workers 1/out-dir varsayılanı; ImportError → `Hata:` rc 2), `--version`, `EVO_QUEUE`/`EVO_RUNS_DIR`, migration bildirimi. Testler: `test_worker_robustness` 22, `test_scenarios_validation` 35, `test_runner_cli` 5, `test_runner_cancel` +1.
- **Doküman + betikler + orchestrator:** `scripts/_demo_common.py` (`PanelClient`, `http_json`, `wait_settled`, `wait_all_running`, `worker_command`, `unique_summary_path`…), `scripts/README.md`; `w63_demo.py` retention yaşı `max(3,0, gün+1)` (H54; `--telemetry-retention-days 14` canlı BAŞARILI), `w6_demo.py` ok koşuluna motor çıkış kodları/timeout, `w7_batch.py` çakışmasız özet adı + `AdminApp` hata yakalama + sıkı `ok` koşulu; `orchestrator.__version__` düzeltildi, `orchestrator.cli --version`, `run` stub'ı yerine `run-gens` yönlendirmesi (rc 2) + önceki koşum uyarısı (`run-gens --resume` ertelendi); `README.md` v0.16.0 (Hızlı Başlangıç, varsayılan yollar/ortam değişkenleri tablosu, Sorun Giderme, zincir 7 dürüst düzeltmesi, W7 A/B), yeni `docs/operator_guide.md` (30 KB, 10 bölüm); `docs/ux_audit_report.md` (5 ajanlı denetim raporu + §7 düzeltme durumu).

### Changed
- **Zincir 7 dürüst düzeltmesi (W7 aynı-tohum aksiyonsuz taban koşusu):** v0.15.0 worktree'sinden gen_000 tanımlarıyla, seed 44–47, `use_twin_commands=True`, 20 senaryo (`artifacts/w7_baseline/baseline_summary.json`): evrilmiş nesillerle **20/20 aynı outcome**, aynı bileşik skorlar (%80/%90/%90/%80; 0,375/0,425/0,425/0,400); yalnız max G p99 küçük farklarla (ör. gen_002 taban 6,188 vs 6,085; gen_004 taban 5,432 vs 5,995). Zincir 7'deki gen_000 %35 → gen_001–004 %80–90 farkı evrim aksiyonlarından değil; fallback (`use_twin_commands=False`) → twin-real geçişi + farklı seed havuzlarından gelir; evrim aksiyonlarının başarıya katkısı bu zincirde gösterilemedi. README/plan/rapor güncellendi; KALAN'a "tabanı twin-real yap + aksiyonsuz A/B otomatiği" eklendi.
- **Test paketi 500 → 711** (+211); `ruff check .` temiz; kuyruk şeması `w6_queue/3`, 9 sözleşme şeması değişmedi. Sürüm 0.16.0 (`pyproject.toml`, `CITATION.cff`); editable metadata `pip install -e . --no-deps --no-build-isolation` ile tazelendi (`--version` 0.16.0). `plan.md` §19 + Durum/KALAN; `docs/w6_queue_admin_report.md` §14; `docs/ux_audit_report.md` §7; `engine/README.md`, `admin/README.md`, `scenarios/README.md`, `px4_twin/README.md`, `runner_jsbsim/README.md`, `scripts/README.md` güncel.
- **Kalan/ertelenen (dürüst):** A5 yaklaşma-hız yasası (`_VC_LAW_ENABLED=False`), kooperatif iptalin uçuş ortasında kesilmesi, max G >3 g (W7 90'da 14/90: 13 `sensor_noise` + 1 `cg_shift` hard_landing), `run-gens --resume`, TLS canlı el sıkışma testi (`openssl` yok), eşzamanlı bağlantı semaforu, yaygın-parola kara listesi/2FA, morfoloji geri beslemesi, span cezası, Tier-2 toplu doğrulama, telemetri arşivleme, akışlı `done_summaries`/`scenario_map` + breakdown önbelleği, kullanıcı dosyası kilidi + çok makine, ileri şema migration aracı.

## [0.15.0] - 2026-12-22 (W6.3 — güvenlik ve ölçek: kullanıcı/rol/oturum + TLS, parça-içi kooperatif iptal, otomatik telemetri saklama, SQL agregasyonlu değerlendirme, batch_row + queue_job şemaları)

### Added
- **Panel kimlik doğrulama + roller + TLS:** yeni `admin/auth.py` (kullanıcı dosyası JSON; PBKDF2-HMAC-SHA256, varsayılan 200 000 iterasyon; HMAC-SHA256 imzalı `HttpOnly; SameSite=Strict` oturum çerezi, `session_hours=12`, stateless; `add_user/remove_user/set_user_role/list_users/verify_credentials/make_session_cookie/read_session_cookie/cookie_header/role_allows`; CLI `python -m admin.auth add-user|list-users|remove-user|set-role`). `admin/server.py`: auth modları `users|token|open` (açık/token davranışı aynen), `POST /api/login`, `POST /api/logout`, `GET /api/me`, tek tablo `_ROLE_POLICY` (`admin` hepsi; `operator` yazma uçları ama `POST /api/batches/<id>/delete` → 403; `viewer` salt-okunur GET), `users` modunda `X-Admin-Actor` yok sayılır (audit aktörü oturum kullanıcısı; `auth.login`/`auth.logout` kayıtları), `--users-file`, `--session-hours`, `--ssl-cert/--ssl-key` (TLS 1.2+, `Secure` çerez). `admin/assets.py`: giriş katmanı `#login-overlay` (`#login-user`, `#login-pass`, `#login-btn`, `#login-err`), `#who`/`#btn-logout`, rol duyarlı gizleme/disabled (`#ro-note`), 401'de oturum yenileme; users modunda HTML'e token gömülmez. Testler: yeni `tests/test_admin_auth.py` (20), `test_w6_e2e.py` +1 (users modu + roller + audit).
- **Parça-içi kooperatif iptal:** `runner_jsbsim/runner.py` `worker_entry(..., cancel_dir=None)` ve `Tier1Runner.run(..., cancel_dir=None)`; her senaryodan önce `<cancel_dir>/<safe_name(scenario_id)>.cancel` marker'ı varsa senaryo uçuş/telemetri/özet üretmeden atlanır (`_cancel_name` = `safe_name` kuralı). `engine/worker.py` `run_worker(..., cancel_poll_s=1.0)` / CLI `--cancel-poll`: `runs/<batch>/cancel` + iptal gözcüsü thread'i (`_worker_cancel_watch`, atomik marker yazımı), `cancel_dir` yalnız kabul eden runner'a geçir, parça sonunda dizin temizliği. Testler: yeni `tests/test_runner_cancel.py` (5), `test_engine_worker.py` 36 → 45.
- **Otomatik telemetri yaş politikası:** `run_worker(..., telemetry_retention_days=0.0, telemetry_retention_interval_s=3600.0)`; CLI `--telemetry-retention-days`, `--telemetry-retention-interval`; başlangıçta + boş döngüde aralıkla `engine.tools.prune_telemetry(runs_root, older_than_days=days, dry_run=False, now=clock())`; silinen dosya varsa `telemetri saklama: N dosya silindi · X MB`; hata worker'ı düşürmez.
- **SQL tarafı değerlendirme agregasyonu (250k satır sınırı kalktı):** `engine/store.py` `evaluation_aggregates` (counts/outcomes/infra_failures/crash/tailstrikes/max_g(min,max,mean,p99,count)/probability_mass/weighted), `breakdown_aggregates` (5 boyut, `admin/evaluation.py` kovalarıyla birebir), `done_summaries`, `scenario_map`, `failure_reason_counts` (JSON1 `json_extract`/`json_each`, `json_valid` korumalı; sıra sayı azalan, eşitlikte ilk görülme). `admin/server.py`: `_compute_evaluation` sayaç/outcome/weighted/max G/top_failure_reasons'ı SQL'den, `rows`'u `LIMIT/OFFSET` ile okur (`EVALUATION_MAX_ROWS` ve `_done_probabilities` kaldırıldı; offset sınırsız; senaryo haritası yalnız done özeti varsa okunur); `_api_breakdown` SQL kovalarından eski 10 alanlı yanıtı kurar; `_api_compare` `rows_limit=1`. Testler: yeni `tests/test_admin_sql_eval.py` (11), `test_queue_store.py` 23 → 31.
- **İki yeni donmuş sözleşme:** `contracts/schemas/batch_row.schema.json` (18 zorunlu metin kolon, `additionalProperties: false`) + `batch_row.example.json`; `contracts/schemas/queue_job.schema.json` (24 zorunlu çekirdek alan + 5 opsiyonel `get_job` alanı) + `queue_job.example.json`; `contracts/README.md` tablo + sürüm geçmişi; `tests/test_contracts.py` `EXPECTED_STEMS` 7 → 9 (18 → 22 test), yeni `tests/test_w63_contracts.py` (13 test). Çekirdek 7 sözleşmenin içeriği/sürümü değişmedi.
- **Demo:** `scripts/w63_demo.py` — users modu panel (admin + viewer), gerçek uçuşlu parça-içi iptal, otomatik telemetri saklama ve 30 000 işlik sentetik partide `/evaluation` + `/breakdown` ölçümü.

### Changed
- **Gerçek uçuşlu W6.3 demosu:** `python scripts/w63_demo.py --flights 4 --big-batch 30000 --queue artifacts/w63_demo_run2/queue.sqlite3 --runs-dir artifacts/w63_demo_run2/runs` → BAŞARILI: users modu (oturumsuz 401, yanlış parola 401, admin girişi 200, viewer GET 200 / POST 403, sahte `X-Admin-Actor` yok sayıldı); tek motor `--workers 1 --chunk 4 --cancel-poll 0.5 --telemetry-mode all` (gerçek JSBSim): iş #4 `running` iken iptal istendi → `cancel_requested`; sonuç 3 done (full_success) + 1 canceled, 0 failed (parça 23,3 sn); iptal edilen işin telemetrisi 404, done iş 76 001 satır (dönen 497); `cancel` dizini temiz; 3 gün eski sahte telemetri worker başlangıcında silindi ("1 dosya silindi · 0.002 MB"); 30 000 iş 4,30 sn'de üretildi, `/evaluation?rows_limit=5` 333,8 ms (5/30000, truncated; son sayfa `rows_offset=29995` 5 satır, truncated=false), `/breakdown` 1 358,2 ms; audit: auth.login(admin-user, viewer-user), batch.generate(admin-user), job.cancel(admin-user, iş #4). Headless Edge ile giriş katmanı, admin dashboard (audit kartı) ve değerlendirme ekran görüntüleri doğrulandı.
- **Test paketi 429 → 500** (+71: admin_auth +20, admin_sql_eval +11, contracts +4, w63_contracts +13, queue_store +8, engine_worker +9, runner_cancel +5, w6_e2e +1); `ruff check .` temiz; kuyruk şeması `w6_queue/3` kaldı. Sürüm 0.15.0 (`pyproject.toml`, `CITATION.cff`); `plan.md` §18 + Durum/KALAN; README W6 bölümü + sözleşme tablosu; `docs/w6_queue_admin_report.md` §13; `admin/README.md`, `engine/README.md`, `contracts/README.md` güncel.

## [0.14.0] - 2026-12-22 (W6.2 — ölçek, adalet, dayanıklılık: kalıcı işçi havuzu, yaşlanan öncelik, exponential backoff, bisect izolasyon, denetim kaydı, sunucu taraflı sayfalama, prune-telemetry, probability faz ağırlığı)

### Added
- **Kuyruk şeması `w6_queue/3` + denetim kaydı (`engine/store.py`):** `audit(id, at, actor, action, target, detail)` tablosu; `w6_queue/1` ve `w6_queue/2` dosyaları açılışta otomatik yükseltilir. Yeni metotlar: `add_audit`, `list_audit` (en yeni önce; limit <1 → `ValueError`, >500 → 500), `count_jobs` (`list_jobs` ile aynı süzgeç). **Adalet:** `claim(..., aging_s=3600.0)` → `(priority + MAX(0, now−created_at)/aging_s) DESC, id ASC` (yaşlı iş her saat +1 etkin öncelik; `aging_s<=0` eski sıra). Testler 18 → 23.
- **Motor işçisi (`engine/worker.py`):** **kalıcı işçi havuzu** `_PersistentPoolRunner` (tek `spawn` Pool ilk `run()`'da kurulur, sonraki parçalarda yeniden kullanılır; `--pool-mode auto|per_chunk|persistent`, `auto`: `workers>1` iken kalıcı, workers=1'de `Tier1Runner` süreç içi; timeout/istisna → dilim düşürülmüş `failure` özeti); **exponential backoff** (`--retry-max-delay`, varsayılan 300; `min(tavan, retry_delay × 2^(deneme−1))`); **chunk-içi bisect retry** (`isolate_runner_errors=True` / `--no-isolate`; zehir senaryo izole edilir, diğer işler tamamlanır); **iptal edilen işin telemetrisi her modda silinir**; `--aging`. Testler 20 → 36.
- **Yönetim paneli API (`admin/server.py`):** `GET /api/batches/<id>/evaluation` sayfalı `rows` (`rows_limit` 500 varsayılan, 1..5000; `rows_offset`; `rows_total`, `rows_truncated`; agregatlar tüm işler üzerinden aynı); YENİ `GET /api/batches/<id>/jobs?status=&outcome=&search=&limit=&offset=&order=` (sunucu taraflı filtre + sayfalama, `total`); `GET /api/jobs` yanıtına `total`; **denetim kaydı** tüm mutasyon uçlarında (`batch.generate/import/retry-failed/cancel/delete`, `job.retry/cancel`, `queue.retry-failed`; aktör `X-Admin-Actor` ya da `admin`) + `GET /api/audit?limit=` + `GET /api/state.audit`. Testler 19 → 29.
- **Panel arayüzü (`admin/assets.py`):** Değerlendirme tablosu sunucu taraflı filtre/arama + sayfalama (`#e-prev`/`#e-page-info`/`#e-next`, "başlangıç–bitiş / toplam iş", offset koruma, 250 ms debounce); Panel'e **"Son işlemler"** kartı (`#audit-table`); Kuyruk `x / total iş`.
- **Senaryo partisi + araçlar (`scenarios/batch.py`, `engine/tools.py`):** `probability` artık otomatik çizilen başlangıç fazının ağırlığını içerir (eksen ağırlıkları × P(tür) × P(faz|tür); açık `onset_phases` listesinde toplam 1; otomatik çizimde varsayılan eksenlerde ≈0,413 — her hücreye tek faz çekilir, beklenen katkı Σ P²); CSV formül enjeksiyonu kaçışı (`label`/`notes` `= + - @ \t \r` → başa `'`, içe aktarımda simetrik çözüm); `engine.tools prune-telemetry --runs-root DIR [--older-than-days 7] (--dry-run|--yes)` (yaş bazlı telemetri dosyası temizliği, `runs_root` güvenlik kontrolü). Testler: scenario_batch 11 → 13, engine_tools 10 → 12.
- **E2E/demo:** `tests/test_w6_e2e.py` 3 → 4 (sayfalı evaluation + `/api/batches/<id>/jobs` + audit + `pool_mode`); `scripts/w6_demo.py` `--pool-mode` bayrağı.

### Changed
- **Gerçek uçuşlu W6.2 demosu (kalıcı havuz):** `scripts/w6_demo.py --flights 4 --engines 1 --workers-per-engine 2 --chunk 2 --pool-mode persistent --telemetry-mode all` → 4/4 done, 0 hata, max G p99 4.443, telemetri 76.001 → 497 satır; motor logu: parça #1 13,1 sn, parça #2 8,3 sn (havuz yeniden kullanımı). `--pool-mode per_chunk` karşılaştırması: parça #2 11,8 sn (tek örneklem; yön göstergesi). Gerçek `artifacts/w6_queue` kuyruğu v2→v3 migrate edildi (10 done korunur). Panelde 120 işlik "Pager demosu" + "Audit demo" partileriyle sayfalama (1–100 / 120 → 101–120 / 120) ve denetim kaydı (batch.generate/retry-failed/cancel; `demo-ajan` aktörü) headless Edge ile doğrulandı.
- Test paketi **393 → 429** (+36); `ruff check .` temiz; sözleşme şemaları değişmedi. Sürüm 0.14.0 (`pyproject.toml`, `CITATION.cff`); `plan.md` §17 W6.2 + KALAN; README W6 bölümü; `docs/w6_queue_admin_report.md` §12 (+ §2/§9 olasılık ifadeleri düzeltildi); `engine/README.md`, `admin/README.md`, `scenarios/README.md` ajanlarca güncellendi.

## [0.13.0] - 2026-12-21 (W6.1 — sertleştirme: heartbeat, kooperatif iptal, telemetri politikası, altyapı hatası, panelden tanım seçimi + kırılım/karşılaştırma + CLI araçları)

### Added
- **Kuyruk şeması `w6_queue/2` + otomatik migration (`engine/store.py`):** `jobs.cancel_requested`, `jobs.infra_failure`; `w6_queue/1` dosyaları açılışta `ALTER TABLE` ile yükseltilir (bilinmeyen sürüm açık hata). Yeni metotlar: `request_cancel` (pending → `canceled`; running → `cancel_requested`), `cancel_running`, `is_cancel_requested`, `touch_worker` (yalnız kalp atışı/durum/güncel iş), `complete(..., infra_failure=)`; `claim` iptal istenmiş işleri almaz, süresi dolan lease'li iptal istekleri `canceled`a düşer; `stats["infra_failures"]`; `list_jobs`/`get_job` yeni alanlar. Testler 11 → 18.
- **Motor işçisi (`engine/worker.py`):** chunk koşumu sırasında daemon **heartbeat** thread'i (`--heartbeat-interval`, varsayılan 10 sn; 30 sn'yi aşan koşuda motor artık "ölü" görünmez), **kooperatif iptal** (runner öncesi/sonrası kontrol; `jobs_canceled`), **telemetri politikası** `--telemetry-mode {all,failed,first,none}` + `--telemetry-first N` + `--telemetry-gzip` (eski `--telemetry` = all), **altyapı hatası tespiti** (outcome failure + failure_reasons boş + max_g 0 → `infra_failure` bayrağı + `error` notu). Testler 10 → 20.
- **Yönetim paneli API (`admin/server.py`, yeni `admin/evaluation.py`):** `--defs-root` (varsayılan `artifacts`) ile **tanım paketi keşfi** (`*_run/autopilot_def.json` + `aircraft_def.json`; `/api/defaults.def_presets`, ilk eleman `__default__`); `generate`/`import` gövdesinde `def_key` ve `options_override` (`use_twin_commands`, `cruise_speedup`); `POST /api/jobs/<id>/cancel` running işte `cancel_requested` döner; telemetri ucu `.csv` + `.csv.gz` okur; `/evaluation` yanıtına `infra_failures` ve `weighted` (olasılık ağırlıklı oranlar) eklendi; yeni `GET /api/batches/<id>/breakdown` (rüzgâr hızı/yön, kütle, arıza türü, başlangıç fazı kovalarında başarı + ağırlıklı oran) ve `GET /api/compare?a=&b=` (A/B + `deltas`). Testler 9 → 19 (+ yeni `tests/test_admin_evaluation.py` 15).
- **Panel arayüzü (`admin/assets.py`):** Senaryo Listesi'nde tanım paketi seçici + `options` alanları; Değerlendirme'de ağırlıklı metrik kartı, "Altyapı şüpheli" kartı, kırılım tabloları, parti karşılaştırma; Kuyruk/Değerlendirme'de çalışan iş için "iptal iste", `iptal istendi`/`altyapı?` rozetleri.
- **Panelsiz kuyruk araçları (`engine/tools.py`):** `python -m engine.tools stats|enqueue-csv|enqueue-generate|purge` (`--dry-run`/`--yes`, `runs_root` güvenliği, `--autopilot-def/--aircraft-def/--use-twin-commands/--cruise-speedup`). 10 test.
- **Uçtan uca test + demo betiği:** `tests/test_w6_e2e.py` (3 test: iki worker aynı kuyruktan, CSV yeniden içe aktarımda 9/9 reuse, durum/iş/telemetri) ve `scripts/w6_demo.py` (gerçek uçuşlu duman demosu: panel thread + paralel motor süreçleri; `--flights/--engines/--telemetry-mode`).

### Changed
- **Gerçek uçuşlu W6.1 demosu (`scripts/w6_demo.py --flights 4 --engines 2 --telemetry-mode all`):** 2 motor süreci aynı kuyruktan 4 senaryoyu koştu (çıkış kodları 0/0), 4/4 done, 0 hata, tam başarı %100, max G p99 4.443 (ort. 4.236), telemetri 76.001 satır → panelde 497 satır (stride 153). Önceki 10 işlik demo kuyruğu (`artifacts/w6_queue`, v1) `w6_queue/2`ye otomatik migrate edildi (10 done korunur). Ek entegrasyon kontrolü: `--telemetry-mode failed` yalnız başarısız işlerin, `first` yalnız ilk N işin dosyasını tutar; `.csv.gz` panelce okunur (200, `compressed: true`).
- Test paketi **338 → 393** (admin_server +10, admin_evaluation 15, queue_store +7, engine_worker +10, engine_tools 10, w6_e2e 3); `ruff check .` temiz. Sözleşme şemaları değişmedi. Sürüm 0.13.0 (`pyproject.toml`, `CITATION.cff`); `plan.md` §16 W6.1; README W6 bölümü güncel; `admin/README.md`, `engine/README.md` güncel; `docs/w6_queue_admin_report.md` §11 eklendi.
- Panel ekran görüntüleri (headless Edge, gerçek kuyruk): tanım seçici (w5_chain gen0–gen4 paketleri keşfedildi), değerlendirme (ağırlıklı metrik, kırılım tabloları), karşılaştırma (A/B fark tablosu), iş detayı + telemetri grafiği doğrulandı.

## [0.12.0] - 2026-12-21 (W6 dalgası — tek kuyruk + motor işçisi + yönetim paneli + senaryo CSV motoru)

### Added
- **Senaryo partisi + CSV (`scenarios/batch.py`):** eksenlerden parametrik tam çarpım (`factorial`) ya da ağırlıklı örneklem (`weighted`); eksenler: `speeds_kt`, `directions_deg`, `mass_fractions`, `cg_offsets_m`, `failure_types`, `severities`, `onset_phases` (boş = tohumlu otomatik çizim). Varsayılan eksenler mevcut 1500 köşelik grid ile **birebir aynı** senaryoları üretir; her satırda `probability` (eksen ağırlıklarının çarpımı); güvenlik sınırı 200.000 satır. CSV sözleşmesi `CSV_COLUMNS` (18 kolon; zorunlu: `wind_speed_kt`, `wind_direction_deg`, `mass_kg`, `failure_type`), `rows_to_csv`/`csv_bytes` (UTF-8 BOM, birebir tur), `parse_csv` (satır bazlı hata listesi, varsayılan türetimler, `jsonschema` ile `scenario.schema.json` doğrulaması). CLI: `python -m scenarios.batch` (`--preset full|small`, eksen bayrakları, `--out`, `--check`, `--mode weighted --count N`). 11 test.
- **Tek kuyruk (`engine/store.py`, SQLite WAL, şema `w6_queue/1`):** `meta`, `batches`, `jobs`, `workers`; atomik `claim` (öncelik + id, `attempts+1`, lease token/süre), süresi dolan lease kurtarma (pending ya da failed), `renew_lease`, `complete`, `fail` (gecikmeli retry), `retry_job`/`retry_failed`, `cancel_job`/`cancel_batch`, `delete_batch` (running engeli), reuse (`scenario_hash + def_hash` → done sonucu kopyalanır), `max_attempts`, `stats`/`list_batches`/`list_jobs`/`evaluation_inputs`. 11 test.
- **Motor işçisi (`engine/worker.py`):** `python -m engine.worker --workers 5 --chunk 10 --poll 1.0 --lease 600 --telemetry` — kuyruktan partiye göre gruplayıp iş çeker, `Tier1Runner` ile koşar, `runs/<batch_id>/summaries/<scenario_id>.json` (+ `telemetry/<scenario_id>.csv`) yazar, `complete`/`fail` işler; `--once`, `--max-chunks`, `--idle-exit`, `--worker-id`; işçi kalp atışı; runner istisnası/eksik özet → retry, geçersiz özet → retry'sız failed. 10 test (sahte runner).
- **Yönetim paneli (`admin/server.py` + `admin/assets.py`, `python -m admin.server --queue … --port 8765`):** motor süreçlerinden **ayrı** `ThreadingHTTPServer` + tek sayfa HTML (harici bağımlılık yok): **Panel** (sayaçlar, işçiler, partiler), **Senaryo Listesi** (eksen formu, presetler, canlı kombinasyon/süre tahmini, CSV indir, üret + kuyruğa ekle, CSV yükle + hata raporu), **Değerlendirme** (`metrics.evaluate` özeti, RCA, başarısızlık sebepleri, outcome dağılımı, filtrelenebilir tablo, iş detayı + telemetri grafiği: İrtifa/AGL/Hız/nz), **Kuyruk** (filtre, retry/cancel, detay). API: `/api/state`, `/api/defaults`, `/api/batches/estimate`, `/api/csv/export`, `/api/batches/generate`, `/api/batches/import`, `/api/batches/<id>/{csv,evaluation,retry-failed,cancel,delete}`, `/api/jobs[…]`, `/api/jobs/<id>[/telemetry|/retry|/cancel]`, `/api/queue/retry-failed`. Varsayılan `127.0.0.1`; `--token` (X-Admin-Token / ?token=), 32 MB gövde sınırı, telemetri yolunda `safe_name`; hash yönlendirme (`#tab=eval&batch=…&job=…`). 9 test (gerçek HTTP).

### Changed
- **Uçtan uca gerçek demo (2026-12-21, varsayılan tanım paketi `def_hash 8797ba1c55fe…`):** panel API'siyle üretilmiş parti (6 senaryo: hız {0, 20, 40} kt × yön 90° × MTOW × arıza {none, engine}) + CSV dışa aktarılıp içe aktarılan parti (4 senaryo: hız {10, 30} kt × {none, flap_gear}); aynı kuyruğa iki motor (`demo-engine-A`: workers 2 / chunk 3, `demo-engine-B`: workers 1 / chunk 2; `--telemetry --idle-exit 6`). Sonuç: **10/10 done, 0 hata**; A 6 iş / 2 parça (15,5 + 15,9 sn), B 4 iş / 2 parça (15,8 + 15,8 sn); tam başarı %100 (6/6 ve 4/4), max G p99 4.443 / 4.601; telemetri 76.001 satır → panelde 497 satır (stride 153). Bu bir evrim/başarı iddiası değil, boru hattı kanıtıdır (ayrıntı: `docs/w6_queue_admin_report.md`).
- Test paketi **297 → 338** (batch 11 + store 11 + worker 10 + admin 9); `ruff check .` temiz. Sözleşme şemaları değişmedi; `contracts/OWNERSHIP.toml` A1 satırına `engine/*`, `admin/*`; `pyproject.toml` paket listesine `engine*`, `admin*`; sürüm 0.12.0 (`pyproject.toml`, `CITATION.cff`); `plan.md` §14.2 klasör haritası + §15 W6; README W6 bölümü ve komutları.

## [0.11.0] - 2026-12-21 (W5 dalgası — 3B Morfoloji Stüdyosu + tanım birikimi + zincir 7)

### Added
- **W5 — `airframe/morphology.py` (3B morfoloji + AeroSandbox):** genler (NACA 4-haneli m, p, t; taper λ; uç burulma — dihedral sabit 2°), `layout_from_geometry` (gerçek uçak yerleşimi: kök/uç kord, MAC, y_MAC, CG, yatay kuyruk `S_h = 0.26·S·(V_H/0.72)`, fin), `tessellate` → **997 düğüm / 890 dörtgen sabit topolojili yoğun quad ağ** (kanat 9 durak × 25 halka, yatay kuyruk 5×17, fin 4×17, gövde 17×14, kanopi 6×7, lüle; 12 bölge). Gerçek **AeroSandbox VLM** (480 panel = 5 yüzey × 12×8; trim CL = 0.35 sekant; `ΔCp = F_n/(q·A)` panel yükü; yoğun ağ → en yakın collocation eşlemesi; 8 tohum × 44 adım VLM akış çizgileri). **NeuralFoil** airfoil değerlendirmesi (65 hücum açısı; Re = 8×10⁶, M = 0.30, n_crit = 9.0). Optimizasyon turları: **Nelder-Mead** airfoil (m∈[0, 0.06], p∈[0.25, 0.55], t∈[0.08, 0.14]; hedef CL'de L/D maks) + **Powell** planform (kanat-yalnız VLM 8×5 trim CDi + μ·eğilme; `J = CDi_wing + μ·bend`, μ = 0.0013; tur başına güven kutusu ±0.10 λ / ±1.2° burulma). Sidecar `morph_gNNN.json` (`w5_morphology/1`, kanonik sha256). CLI: `python -m airframe.morphology --from-run … --out-dir artifacts/w5_morph`. 7 test (`tests/test_morphology.py`).
- **W5 — `timelapse/showcase.py` + `timelapse/showcase_assets.py` (3B Morfoloji Stüdyosu vitrini; stdlib + vanilla JS):** A9 oynatıcı HTML'ine 5. bölüm enjekte edilir: Canvas2D painter sıralı perspektif 3B görüntüleyici (**Yüzey / Basınç ΔCp / Akış / Tel kafes**; orbit, zoom, pan, 4 ön ayar görünüm, önceki nesil hayaleti, düğüm-enterpolasyonlu **morph oynatma**); planform evrimi (üstten, ölçekli), airfoil kesiti evrimi (NACA 4-haneli, kamber çizgisi, t ölçüsü), NeuralFoil L/D eğrisi, planform J/CDi eğrisi, 19 sütunlu nesil tablosu, seçili nesil gen/aero kartı ve gen 0'a göre değişim okları; ΔCp için "panel yükü — yüzey basıncı değil" notu ve gövde şablonu sınırı açıkça yazılır. 9 test (`tests/test_showcase.py`). Çıktı: `artifacts/preview_w5/index.html` (610 KB; 5 nesil, 180 NeuralFoil + 344 planform değerlendirmesi).
- **Tanım birikimi (`orchestrator/run0.py`):** her koşum köküne `aircraft_def.json` + `autopilot_def.json` izi yazılır (snapshot paketi `gen_NNN/` dışında; manifest 4 dosya kalır). `evolve_generation` tabanı kaynak şampiyon paketin koşum dizinindeki izden okur (`_load_source_aircraft_def` / `_load_source_autopilot_def`); iz yoksa eski davranış (example()/DEFAULT), bozuk iz açık hata. `evolution_diff.json`/özet `evolution_base` bloğu taşır. 2 yeni test (`tests/test_evolve_generation.py`).

### Changed
- **Zincir 7 (`run-gens --n 5 --count 20 --seed 43 --root artifacts/w5_chain`, 423,33 sn, 0 hata):** gen_000 %35 → gen_001 %80 → gen_002 **%90** → gen_003 %90 → gen_004 %80; şampiyon gen_002 (skor 0,4250), plateau ile durdu (gen_002→gen_004 net iyileşme 0). Geometri artık birikir: gen1 14.0 m / 29.64 m², gen2–4 14.0 m / 29.60 m² (zincir 6'da gen3–4 9.96 m / 27.87 m²'ye düşüyordu); `fw_throttle_kp` 0.40 → 0.44 → 0.484 → 0.50336 → 0.50551. Zincir 6 verisi (`artifacts/gen0..4_run`) değiştirilmedi.
- **W5 morfoloji serisi (zincir 7 geometrisiyle, `artifacts/w5_morph`):** airfoil NACA 0012 → NACA 1208 → NACA 1308; L/D_af 62.80 → 78.43 → 78.60 (sonra plato); planform λ 1.000 → 0.900 → 0.801 → 0.701 → 0.601, burulma 0 → −3.34° → −2.70°; J (kanat-yalnız trim CDi + μ·bend) 0.011662 → 0.006588 (−%43.5; gen1→gen4 aynı geometride −%4.6). Tam uçak VLM: CDi 0.01036 → 0.00574, L/D toplam 22.00 → 34.40 (+%56.4; gen1→gen4 −%1.9 — kuyruk etkileşimi sınırı). 14.0 m açıklık limit kutusunun üst sınırı.
- Test paketi **281 → 297** (morphology 7 + showcase 9); repo geneli ruff temiz. Sözleşmeler değişmedi (`contracts/` dokunulmadı). Sürüm 0.11.0 (`pyproject.toml`, `CITATION.cff`).
- README/plan/`timelapse/README.md` W5 durumuyla güncellendi; kanıt raporu `docs/w5_morphology_report.md`.

### Fixed (yeni W5 kodu — yayın öncesi yakalandı)
- Yoğun ağ uç kapağı dörtgenleri (kanat/yatay kuyruk/dikey kuyruk): hatalı eşleme (son hücre dejenere, uçta boşluk) doğru çift eşlemeyle düzeltildi; uç kapağı dörtgenleri artık kapanır (testli).
- `bend_index` trapez sayısal integrali yerine kapalı form → `bend_index(1.0) == 1.0` tam.
- Vitrin eğrileri: payload'daki kümülatif turlar her nesilde tekrar sayılıyordu (447/889 yerine 180/344); morph yüzdesi tek saat (`clockNow()`) + [0, 1] kırpma ile taşmaz.

## [0.10.0] - 2026-12-21 (W4 dalgası — dürüst telemetri + RCA→gövde döngüsü + ikiz hız yasası + Tier-2 spike + zincir 5/6)

### Added
- **A10 — `flight_summary` şema 1.2.0:** `failure_reasons` enum'una üç kanonik etiket (`no_touchdown_float`, `goaround_abort`, `shear_energy_unmanaged`) ve opsiyonel `touchdown{agl_ft,sink_ms,vc_kt,timestamp}` bloğu; 48 yeni test (226→274); CI fresh-clone import dumanı; kanıt-tier `tests/data/proof/`; teslim notu `docs/w4_a10_delivery.md`.
- **A7 — RCA kuralları 6–9:** `flare_speed_law`, `approach_energy_excess`, `lateral_energy_mgmt`, `shear_energy_mgmt`, `heavy_shear_crash`; ACTION_TABLE 16→28 aksiyon / 11 etiket (`metrics/engine.py`, `metrics/actions.py`).
- **A2 — RCA→gövde tam döngüsü:** `AirframeDesigner.optimize` gerçek (RCA ağırlığı → `optimizer.optimize_wing`; boş RCA'da uyumluluk yolu); K2: `_G_LIMIT` lazy import (tek kaynak `metrics.strategy.MAX_G_LIMIT`); `airframe/evolve.py` ACTION_TARGET_MAP 18 ayrık hedef.
- **A6 — Tier-2 gerçek koşum spike'ı:** `px4_sitl/{container_boot,mavlink_capture,_lazy,sitl}.py` (pymavlink lazy, `pyproject` `[sim]` extra); PX4 v1.18.0 + JSBSim konteyner boot 2,94 sn, **53.804 MAVLink çerçevesi / 90,02 sn / 0 parse hatası**, temiz kapanış RC=0 (`artifacts/a6_tier2_spike/`).
- `px4_twin/channel_map.py`: `_REFERENCE_GAIN_KEYS` istisnası — `fw_approach_speed_kt` kt referansıdır, kanal sürücüsü değildir (FAZLA üretmez).
- Paket/CI: `CITATION.cff`, `CODEOWNERS`, form tabanlı issue şablonları, sürüm notu kategorileri; CI Python 3.11/3.12/3.13 matrisi, salt-okunur token izni, eski koşuların iptali; paket üst verisi (anahtar kelimeler, sınıflandırıcılar, proje bağlantıları); `docs/engineering/{gradient_evolution,flare_touchdown}.md`.

### Changed
- **A4 — dürüst telemetri:** AGL>100 ft max-G muafiyeti kaldırıldı (dürüst `max_g` 100 Hz CSV kafesinden `g_acc`), `_touchdown_step()` üç koşullu temas algılama, `NEW_FAILURE_REASONS` kanonik + `touchdown` bloğu + iç `dive_vc_kt`. Batarya OVERALL PASS (CSV↔özet G farkı 0, determinizm sha eşit; `artifacts/a4_w4/`).
- **Zincir 6 (onarım sonrası, `run-gens --n 5 --count 20 --seed 43`, 412,87 sn, 0 hata):** gen_000 %35 → gen_001 %80 → gen_002 %85 → gen_003 **%90** → gen_004 %80; şampiyon gen_003 (skor 0,4250); tur başına uygulanan aksiyon 9/5/5/2; evrilmiş nesillerde crash 0 (zincir 5'te 66/80'di). Aynı-tohum aksiyonsuz taban kontrolü (`run-gen0 --seed {44..47}`): %40/%30/%35/%25 (26/80 = %32,5) → evrim katkısı +40…+55 puan (evrilmiş 67/80 = %83,75). Timelapse: `artifacts/preview_final/index.html` (5 nesil, 4 panel gerçek).
- README: canlı demo bağlantısı, mermaid akış şeması ve ölçülen sonuçlarla **Mevcut Durum** bölümü (hedefler ile ölçümler ayrıldı); gradyan ve flare bölümleri `docs/engineering/` altına taşındı.

### Fixed
- **A5 ikiz hız yasası devre dışı (`_VC_LAW_ENABLED=False`, `9e20afb`):** zincir 5'te twin'li nesillerin 66/80 crash'inin kök nedeni — faz ≥4'te `agl>150 ft` burun-yukarı bleed ve `agl<150 ft` burun-aşağı glide; gaz PI'ı eski faz hız hedefinde kaldığından yasa uçağı yavaşlatamıyor, yalnız süzülmeyi dikleştirip temas batışını derinleştiriyordu (temas 232–266 kt, batış 4,0–11,3 m/s). Anahtar kapalıyken davranış W3-C twin'dir; yasa gaz hedefi uyumu + kapı-altı terim düzeltmesiyle yeniden açılacak.
- **Zincir 5 (ilk W4 ölçümü, başarısız):** gen_000 %35; gen_001–004 %15/%15/%25/%10, 66/80 crash; şampiyon gen_000 (%35); arşiv `artifacts/arch_chain5/`. W4 ölçüt değerlendirmesi: aksiyon ✓, CSV↔G ✓, Tier-2 telemetri ✓, zincir ortalaması ≥%80 KISMEN (tüm nesiller %74,0; evrilmiş 4 nesil %83,75) — `docs/w4_closing_report.md`.
- **0.9.1 sonuç yorumu düzeltildi:** zincir 4'te dört evrim turunda da 0 aksiyon uygulandı, gövde ve kazançlar değişmedi. Başarı oranı ve şampiyon skorundaki artış, nesil başına farklı senaryo tohumlarından gelir; evrim kanıtı değildir.
- 7 bayat test-pini (11 etiket, 28 satır / 18 hedef, 12 harita, 29 vaka); README'de bozuk durum rozeti ve GitHub'da oynatılmayan video etiketi; `SECURITY.md` desteklenen sürüm tablosu (0.4.x → 0.9.x).

## [0.9.1] - 2026-12-18 (bağlantı kapanış dalgası — 3 ajan + koordinatör)

### Added — Faz 3 bağlantı zinciri kapatıldı
- **A2 (W3-A) + koordinatör:** **Gerçek VLM mesh zinciri** — `airframe/mesh_export.py` (`export_aircraft_mesh`: kanat istasyon düğümleri AeroSandbox `WingXSec` ile birebir, ≤1e-6 m) + `run0._generation_mesh` devri; **yer tutucu dönemi kapandı**: `aircraft_mesh.json` artık 28 nokta/38 kesim gerçek wireframe, açıklık gen0 ±4,98 → gen1 ±7,0 m (%40,6) mesh'te görünür (`b319cbf`).
- **A4 (W3-C):** **Varyant-adaptif flare + ikiz yetki devri** — zincir 3'ün kök nedeni iki katmandı: (1) gerçek modda ikiz tabanın flare komutlarını EZİYORDU (flare penceresinde elevator+rölanti gazı tabana devredilir; yatay/süruptör ikizde kalır), (2) dar kapı (>2,2 m/s) yumuşak varyantları kapsamıyordu → AGl-birincil iki katman (eşiksiz girişte latch + balloon'da rearm). Şema v1.1.0 tüketimi: `descent` gerçek faz, `payload.margin_kg` doğrulama (çift-sayım ölçülerek reddedildi) (`99db424`).
- **A3 (W3-D):** Senaryo üretimi şema v1.1.0 dolgusu — 6 fazlı `phases` dizisi (descent açıkça duruyor) + MTOW-üstü `payload.margin_kg` türetimi; 1600 köşeli havuz jsonschema VALID; tier2 determinizmi birebir korundu (`8eb9539`).
- **A9 (W3-B):** Timelapse gerçek panel + **5-nesil tasarım-evrimi animasyonu** — SVG morf (0,6 sn/nesil, CSS transform, hayalet katman), dürüst rozet matrisi (mesh: source/12-düğüm eşiği; graph: ≥5 bağ), tek-nesil davranış aynen (`0bf9833`).

### Milestone — Başarı oranı uçtu: %0 → %33 → %33 → %100 → %67
- **Zincir 4** (seed 43, 5 nesil, 105 sn, 0 hata): gen_000 %33,3 → gen_003 **%100,0 tam başarı** → gen_004 %66,7; skor zinciri 0,3015 → **0,6202** (+%106), şampiyon 3 kez meşru değişti, plateau YOK (evrim sürüyor — karar 17 eşiği aşılıyor). Zincir 3'te varyantlar hep %0'dı; adaptif flare bağlantısı kaldıraç oldu.
- Timelapse final: `artifacts/preview_final/index.html` — 5 nesilde **4 panel de GERÇEK**, tasarım evrimi animasyonlu.
- **Kalıntı (dürüst):** iki partial sonuçta ikiz 204–216 kt hız yasasıyla 5,6 ft eşiğinde takımı sıkıştırıp temassız bırakıyor (failure/nz yok) — kalıcı çözüm ikizin hız yasası (A5 sahası, sonraki dalga).

## [0.9.0] - 2026-12-18 (gündüz dalgası — 5 ajan + koordinatör)

### Added — Faz 3 dalga 2 (W2: 6 teslim + Tier-2 çift-sim)
- **A4 (W2-A):** **Flare/temas nz kırıldı** — üç mekanizmanın birleşik kök nedeni: (1) 1500 ft dalışın `th_lo` kıskacında doyması → burun-aşağı 2,3–3,4° temasta nz 4,2–6,5 g; (2) bu FCS'te **pozitif elevator = burun aşağı** (ölçülmüş) → `−kd·q` anti-sönüm yerine karşı-sönümdü; (3) temas sonrası hdot beslemesi sekme döngüsünü besliyordu (14–15 g tepeler). Düzeltme: latch'li AGl+batış kapılı flare penceresi (batış-servosu → 3,0 ft/s hedef, anti-windup), işaret düzeltmesi + temas sonrası pitch-kilit + yumuşak derotasyon (`d680ef5`).
- **A5 (W2-F):** İkiz flare takip tuning — rate filtre τ 0,20→0,12 (flare faz gecikmesi), kazanç revizyonu, doğrulama vakaları genişledi (`dc1c4e6`).
- **A2 (W2-C):** **Motor itki kapısı** — `export_engine_patch` (F100 turbofan XML, 5 etiket yaması), ölçülmüş spool yasası **r = 68/(BPR+3) %/s** (wiki'deki 90 sabiti ölçümle reddedildi; τ = 35/r), `ENGINE_TARGET_MAP` ile evrim hattına 3 itki hedefi bağlandı; Gen 0 bayt-bayt kimlik + JSBSim gerçek yükleme kanıtlı (`5efe3fc`).
- **A6 (W2-B):** **F-16U köprü reçetesi** — `bridge_recipe.py`: PX4 v1.18.0 kaynağından satır referanslı okuma; **1040 slotunun dolu olduğu tespiti** (çift-kaynak çakışması olacaktı) → resmi özel-model aralığından **22000**; 3 yama noktası + kopya haritası üretici (`a65018c`).
- **A3 (W2-D):** **Tier-2 önceliklendirme** — `tier2_priority.py`: sınırda-skor (0.20 rüzgâr + 0.15 aşırıyük + 0.35 arıza + 0.30 faz) + tür-faz **hücre garantili** seçim; budget=12 → 12/20 hücre, budget=25 → 20/20; determinizm SHA kanıtlı (`575a785`).
- **A10 (W2-E):** **Senaryo şeması v1.1.0** — opsiyonel `payload.margin_kg` (A2 hedefi sözleşmeye bağlandı), `onset_phase` enum'una `descent`, opsiyonel `phases` dizisi; çift-şema geriye-uyum kanıtı (v1.0.0 örnekler yeni şemada VALID) (`0363faf`).
- **Koordinatör — Tier-2 çift-sim zinciri (admin'siz):** PX4 v1.18.0 konteynerde derlendi (**1160/1160**, `bin/px4` 50,6 MB); JSBSim C++ **v1.3.3** kaynak kurulumu (pip sürümüyle eşleşen; 4 gizli engel çözüldü: dev başlıkların yokluğu hedef bloğunu sessizce atlıyordu, boost_filesystem, C++17, Engines kopya boşluğu) (`4cfc893`+`b671f29`).

### Milestone — İlk gerçek JSBSim↔PX4 çift-sim koşumu + zincirde ilk tam başarı
- **F-16U çift-sim boot smoke:** `Simulator connected on TCP port 4560` — JSBSim v1.3.3 FDM + gerçek PX4 otopilot + köprü tek konteynerde; SYS_AUTOSTART=22000 bizim gövde dosyasıyla; 100 sn yaşam kanıtı (`artifacts/a6_bridge_smoke_keylines.txt`).
- **Zincir 3 (seed 43, 123 sn):** gen_000 baseline **%33,3 tam başarı — zincir tarihinde ilk kez** (batış 0,61–0,63 m/s, tema nz ≤1,73 g); şampiyon kuralı tekrar-sarma + değiştirme + plateau duruşu çalışıyor.
- **Ölçülmüş yeni hedef:** varyant flare bandı hassasiyeti — evrimleşmiş gövdeler ≤2,2 m/s yaklaşıyor → flare kapısı (`batış >2,2`) ateşlenmiyor → 1,97–2,10 m/s temasta hard_landing. Kapı AGl-birincil/adaptif yapılacak (sonraki dalga, dar hedef).

### Changed
- Test paketi **206 → 226** (şema v1.1.0: +20). Repo geneli ruff temiz.
- Disk felaketi temizlendi (eski oturum çöpü 86 GB; boşluk 1,1 → 104 GB).

## [0.8.0] - 2026-12-18 (sabah dalgası — 5 ajan + koordinatör)

### Added — Faz 3 derinleşmesi (5 ajan paralel dalgası, koordinatör entegrasyonu)
- **A2:** Yapısal kanat fiziği — `optimize_wing(impose_structural=True)`: kütle geri-beslemesi (kanat kesri 0.13, alan çapası Gen 0) + karar 16 max-G sert cezası → optimum kutu üst köşesinden **iç bölgeye çekildi** (ölçümlü: b=14.0, **S=29.651 m²**, J %43.29↓, `n_limit=2.81` ≤ 3.0, MTOW_est 12053 kg) (`eada198`).
- **A2:** **Aero tablo scaling katmanı** — `xml_export(aero_scaling=True)`: LIFT α-eksenli tablolar + CDDh polar'ı VLM oranlarıyla ölçekler (41 tablo stok f16 açıkğı kapandı); Gen 0 çapası tablolara dokunmaz (bayt-uyum), determinizm sha256 eşit, JSBSim iki model yüklendi (α=5° CL 0.4096→0.4461) (`eada198`).
- **A5:** **Lateral tutuş komple yenileme** — rota→bank PI kaskadı (integral + windup guard), enine-iz PD (`cross_m`), NPFG-ayrımlı integral disiplini, yerde merkez-tutuş, ikiz sadakat ekleri (theta slew, q-kazanç); **kök neden: P-only dış döngü kalıcı crosswind biası** — 6 kök neden raporu + 29 doğrulama vakası (`controller.py` + `verification.py`).
- **A4:** **Go-around = yarı başarı** koşumda (karar 9): sapma>200 m / flare batış>6 m/s / hız<130 kt tetikleri + AGL ve itki koruyucuları; GA kaza ikamesi değil (grid'de doğrulandı) (`0edf64e`).
- **A4:** Arıza derinliği — engine **spool-down** (τ=1.8 sn), flap_gear şiddet-bantlı (donma/rampa/normal), cg_shift üstel rampa, sensor_noise baro+hız kanalları (eski RNG dizileri korunur) (`0edf64e`).
- **A3:** **Stratified arıza profili** — `FailureDistribution` + `gen_failure_stratified`: 20 tür-faz hücresinde dengeli matris, kritik-faz öncelikli ağırlıklar, tür-bantlı şiddet; taban dağılımı yenilendi (karar 33) (`c500dba`).
- **A1:** **Şampiyon seçim kuralı** — `CompositeScore` (tam×1.0 + yarı×0.5 + G-ceza×0.3 + tailstrike×0.2), promote eşiği +0.0001, HOLD'da tekrar-sarma (reddedilen adayın paketi korunur); plateau şampiyon zincirinden (karar 34) (`09ddd95`).
- **Koordinatör:** `px4_sitl/container.py` — Tier-2 **Docker B planı** (admin'siz; `wsl --install` gereksiz): tarama + kurulum planı; daemon v29.7.2 canlı doğrulandı (karar 32) (`d790d89`).
- **Koordinatör:** `_twin_state`'e `cross_m` beslemesi — A5'in enine-iz döngüsü uçuşa bağlandı (karar 37) (`d0fcb26`).
- **Koordinatör:** Zincir yapısal moda bağlandı — `GRADIENT_IMPOSE_STRUCTURAL=True` (karar 35) (`eada198`).

### Milestone — Yatay tutuş çözüldü (entegrasyon zinciri, gerçek)
- `run-gens --n 5 --seed 43` (5 ajanın işi tek ağaçta, 125 sn): sapma **246–3292 m → 0,1–0,2 m** (binlerce katı iyileşme), max_g_p99 3.323→**1.593**, şampiyon kuralı + tekrar-sarma + boost merdiveni ×1→×4 + dürüst plateau duruşu canlı. **Kalan tek engel (ölçülmüş):** TD-anı nz sivrilmesi >3,0 g → `hard_landing` (batış 2,0–2,2 m/s zaten yumuşak; flare derotasyon rötuşu — sonraki dalga).

### Changed
- Test paketi **198 → 206** (container 8, twin doğrulama genişlemesi); `test_twin_state_projects_exactly_state_keys` yeni 10+cross_m sözleşmesine güncellendi.
- Timelapse yenilendi: `artifacts/preview_night2/index.html` (entegrasyon zincirinin gerçek verisi).

## [0.7.0] - 2026-12-18 (gece vardiyası 3)

### Added — Faz 3 açılışı (gradyan evrim + gece koşusu)
- **A2:** Gerçek gradyan-tabanlı `optimize_wing` — hedef `J = CDi(seyir CL) + ε·CD0` (gerçek VLM polar fit), limit kutusu kısıtlı, casadi adım-alt-problemi + Armijo; **J₀ 0.0605 → J* 0.0252 (%58,2)**, 8 iterasyonda yakınsama, deterministik; `apply_optimized` → XML (`wingarea` 300→430,6 ft², `wingspan` 45,9 ft — `visible=True`) → **JSBSim `load_model: True`** (`f945d3e`).
- **A1:** `run-gens` çok-nesilli sürücü — plateau erken-dur, süre bütçesi, hata-toleranslı zincir; gerçek 2-nesil koşum 116 sn (`85c6c1a`).

### Milestone — İlk gerçek plateau duruşu
- `run-gens --n 5` → **5 planlandı, 3 koşuldu, sistem durdu**: son 3 geçerli nesilde net iyileşme 0,00 pp < %0,05 eşiği (plan §2 karar 17 birebir) — 77,6 sn toplam. Zincir: gen_000 max G 3,323 → gen_001 1,552 → gen_002 1,531 (max G %53 düştü; başarı oranı 0'da kaldı — dürüst gözlem: kazanç/profil aksiyonları G'yi iyileştiriyor, başarıyı yatay tutuş sorunu sınırlıyor; Faz 3 devamının hedefi).

### Added — Faz 3 açılışı (gradyan evrim + gece koşusu)
- **A1:** Strateji zincirde — plateau artık ANINDA durdurmuyor: A7 boost merdiveni şansını kullanıyor (×1→×4), zincir hafızası ağırlıkları biriktiriyor; **gerçek 5/5 nesil koştu (146 sn)**, ×4 tavanında da durgunluk sürünce dürüstçe durdu — derin kısıt teşhis edildi (yalın kanat J'si kutu köşesi + görev-katmanı arızaları) (`ca5e3b7`).
- **A1:** Gradyanlı evrim turu — RCA'nın `wing.area` hedefi `optimize_wing`'le yön buluyor (kör ±%2 yerine gerçek gradyan); soğuk ilk tur +26,7 sn, **sıcak nesil başına 0,59 sn**; optimizer çökerse eski yola düş (bayt-uyumluluk kanıtlı) (`ba3e3f4` zinciri: `3eff7ca`→`ca5e3b7` arası).

## [0.6.0] - 2026-12-18 (gece vardiyası 2)

### Added — Faz 2 açılışı (evrim döngüsü gerçek)
- **A1:** `run-gen0 --evolve` — **ilk otomatik evrim turu**: gen_000 RCA'sı → 5 aksiyon → 4 uygulandı (flare kazancı +%9, throttle +%6, flare faz kapısı, kanat +%0.8) → gen_001 gerçek koşum (twin real, 63.9 sn) → paket + defter + fark; max G 2.771 → 1.574 (`8644329`).
- **A2:** `airframe/evolve.py` — aksiyon→gövde uygulaması (16 hedefin tam kapsam kaydı: 5 apply/10 foreign/1 pending; dinamik clamp kanıtlı) + **iniş takımı XML bağlama** (BOGEY z oran-ölçekleme; Gen 0 kimliği bayt-bayt korunur) (`1ec7f29`, `568e514`).
- **A5:** `px4_twin/evolve.py` — kazanç bacağı (5 kazanç eşlemesi + 2 yapısal blok; roundtrip + NaN duman kanıtlı) (`c010605`); aliasing fix (A10 bulgusu) (`28df44f`).
- **A3:** Görev profili bacağı — `apply_profile_actions` (speed_margin, sınırlı; `gen_mission_scenarios(profile=...)`) (`02b5f22`).
- **A4:** Tier-1 ölçekleme profili — gerçek uçuş/sn eğrisi; düzeltme: gerçek uçuş 8,96 sn → 1M/5 işçi ≈ 635 saat (plan §10 revizyonu, karar 30: Tier-1 15–30k/nesil) (`6ca51c9`); **batış metriği kök-neden düzeltmesi** (td_sink vs sink_max etiket birleşmesi; şema tanımına uygun temas penceresi ortalaması) (`5f40341`).
- **A8:** Nesil defteri — `build_ledger`/`plateau_check` (3 nesil <%0.05 kuralı) + `ledger_table` CLI (`42ff63a`).
- **A9:** Oynatıcı gerçek veriye bağlandı — `--from-run` (gerçek yörünge + metrik paneller; yer tutucularda dürüst rozet) (`103015c`).
- **A10:** +75 test → **198 test** (evrim zinciri, defter, batış, ikiz polarite) (`9a4a4be`, `893e5ee`).

- **A2:** **AeroSandbox 4.2.10 py3.14'te kuruldu** (wheel'ler mevcut, çakışma yok) → `designer.analyze_wing` gerçek VLM: CL_α 3,309/rad, CD0 0,00518, k≈1/(πeAR) ✓; duyarlılık kontrolü ±%2 alan; maliyet: ısınma sonrası VLM ~0,02 sn (Faz 3 maliyet verisi) (`ba3e3f4`).
- **A4:** Seyir sıkıştırma `cruise_speedup` — 4× → **%29 duvar kazancı** (outcomes korunur; 8× G>3 nedeniyle reddedildi; speedup=1 bayt-determinizmli) (`d80a9f0`). **Karar 31:** gece Tier-1 koşularında 4×.
- **A1:** Profil bacağı zincire bağlandı — 5/5 aksiyon uygulanıyor; `profile.json` izi + nesiller-arası profil birikimi (`3eff7ca`).
- **A1:** `run-gens N` — çok-nesilli sürücü: plateau erken-dur, süre bütçesi, hata-toleranslı zincir; gerçek 2-nesil koşum 116 sn (`85c6c1a`).

### Fixed
- A10'un bulduğu aliasing: `PX4Twin.step` döndüğü sözlüğü dahili durumla paylaşıyordu (`28df44f`).
- A4'ün profil koşumunda görünen batış tutarsızlığı: iki ölçüm tek etikette birleşmişti — sözleşme alanı artık temas penceresi ortalaması (`5f40341`).

## [0.5.0] - 2026-12-17/18 (gece vardiyası)

### Added — Faz 1 kapanışı (kapalı döngü GERÇEK)
- **A5:** Gerçek `PX4Twin.step()` — ampirik polarite probuyla (JSBSim f16 üzerinde ölçülmüş: elevator += burun aşağı, rudder havada ters) PID hukuku; sentetik bitki doğrulaması **22/22 PASS** (`px4_twin/verification.py`); dönüş sözleşmesi: 6 drivable kanal sözlüğü (`af7ec33`).
- **A4:** İkiz komut bağlama — `--twin real|fallback`; fallback Gen-0 v1 ile **bayt-bayt özdeş**, real modda 3/3 uçuş uçtan uca tamam; ilk ölçülmüş evrim hedefi: **yatay tutuş** (merkez hattı 246–3.292 m açılıyor, G ~2,5→1,5) (`804604c`).
- **A1:** `run-gen0` uçtan uca mini-nesil — plan→senaryo→gerçek koşum→metrik→snapshot(sha256 doğrulandı)→olay günlüğü; Gen 0 tabanı: **%33,3 tam başarı** (`04934c6`).
- **A10:** İş-mantığı test paketi: **21 → 123 test** (`22c4d81`).

### Added — Faz 1 (dalga 5, ajanlar paralel)
- **A2:** F-16U dönüşüm katmanı (`ConversionSpec`/`convert`/`compare`: pilot −136 kg, aviyonik +45 kg, payload 0–200 kg, %MAC ilk-geçiş tahmini) + **parametrik f16 XML üreticisi** (`export_f16_variant`: gerçek JSBSim `f16.xml`'i patch'leyip self-contained varyant dizini yazar; JSBSim `load_model` + `load_ic` ile doğrulandı; `mass_balance_xml` çift-sayım hatası düzeltildi) (`8435263`, `bbf2e7e`).
- **A4:** jsbsim 1.3.3 `.venv`'e kuruldu; **smoke test** (f16 + reset00, gerçek koşum) → Tier-1 maliyet sabiti: 0,019–0,020 ms/adım, tam görev ≈ 1,16 sn, 1M/5 işçi ≈ 65 saat üst sınır (dengeleyici kollar plan §10'a işlendi) (`086807a`).
- **A5:** f16 FCS ↔ PX4 kanal haritası: ham XML'den doğrulanmış **10 gerçek kanal**, `drivable`/gömülü-yasa bayrakları, bypass raporu (Risk 1) (`65c0a32`).
- **A6:** Tier-2 readiness taraması: bu makine **WSL_ONLY** (yalnız docker-desktop dağıtımı); `BridgeConfig` + `launch_command` (`make px4_sitl jsbsim_f16u_jet`) + sıralı `setup_plan` merdiveni; kurulum sabah onayına bırakıldı (`0ebc7f5`).
- **A1:** Gen 0 plan üretici (`plan-gen0`, %5 huni kuralı, append-only olay günlüğü) (`22a4fa0`).
- **A3:** Tam görev profili motoru: 6 fazlı F-16 ölçekli profil (760 sn), rüzgâr zarf ölçekleme, sözleşme-uyumlu senaryo üretimi (`22a4fa0`).
- **A7:** Kök neden → evrim aksiyonu haritası (16 aksiyon, birleştirme + ağırlık sıralaması) (`96bfbdb`).
- **A8:** Snapshot okuyucu: `verify_hashes` (yeniden sha256), `diff_generation` (nesil delta raporu), CLI (`verify`/`diff`) (`63ff14b`).
- **A10:** İş-mantığı test paketi: **21 → 123 test** (6 yeni dosya, <4 sn) (`22c4d81`).

### Changed
- Remote URL'e kullanıcı adı gömüldü — GCM iki-hesap belirsizliği giderildi, etkileşimsiz push çalışıyor.
- Dependabot PR'leri birleştirildi: actions/checkout v7, actions/setup-python v7 (`c93d900`).
- README hero görseli tam genişlik; görseller `assets/`'e alındı, galeri bölümü (`78bf0c0`, `b2e164e`).

### Decisions
- **Faz 0 kapatıldı:** jet modeli taraması → **F-16** (tek `PRODUCTION` modeli; rapor `docs/jet_model_scan.md`) (`351f928`).
- **Karar 29:** F-16 → F-16U insansızlaştırma hattı; Gen 0 = insanlı referans (`a3cebec`).

## [0.4.1] - 2026-12-17

### Added
- **Dalga 0:** A1 orkestratör (`config`/`state`/CLI); A3 senaryo motoru (1.500 grid köşesi + seeded Monte Carlo, deterministik); A10 sözleşme altyapısı (7 JSON Schema + geçerli örnekler + `OWNERSHIP.toml`) ve 21 test.
- **Dalga 1:** A2 gövde (`AircraftDefinition`, sabit `LimitBox`, XML export iskeleti, lazy AeroSandbox); A4 JSBSim koşumcu (`Tier1Runner`, 5 işçi, batching gerçek); A5 PX4 ikizi (`PX4Twin` sözleşme gidiş-dönüşü + gerçek PID/slew/saturation yardımcıları); A6 PX4 SITL (`Tier2Runner`, **gerçek** `detect_wsl()`/`check_px4_install()`).
- **Dalga 2:** A7 metrik/RCA motoru (**gerçek** `evaluate`, kural tabanlı `classify_root_cause`, `detect_plateau`); A8 snapshot yazarı (`gen_NNN` paketi, sha256'lı manifest, parquet→jsonl fallback); A9 timelapse oynatıcı (tek sayfalık HTML, 4 panel: tel kafes canvas / Mermaid / yörünge SVG / performans eğrileri + generation slider).
- Tanıtım videosu (`assets/evolution_concept.mp4`) ve README gömümü.
- Üçüncü taraf bildirim dosyası (`THIRD_PARTY_NOTICES.md`) + README teşekkür tablosu.

### Changed
- `pyproject.toml`: lisans alanı SPDX biçimine geçildi (setuptools ≥77 uyumu).
- Kod tabanındaki tür hataları ruff TRY004 gereği `ValueError` → `TypeError` olarak ayrıştırıldı.

### Fixed
- `cg_fraction` sözleşme örneği 0.42 → 0.31 (sabit limit kutusuyla uyum — A2 çapraz bulgusu).
- A8: `champion_flight` boş payload durumunda sıfır satırlık jsonl yazımı (sözleşmedeki `minLength: 1` korunur).

## [0.4.0] - 2026-12-17

### Added
- 30 kararlık tasarım anketi sonuçları; plan v0.4 olarak `plan.md`'de (Karar Kaydı §2).
- 10-Agent paralel yürütme mimarisi: A1–A10 rolleri, klasör sahipliği, 7 donmuş sözleşme, dalgalar (plan §14).
- Profesyonel repo iskeleti: README, CI (lint + test), pyproject, .editorconfig, pre-commit.
- `contracts/`: 7 JSON Schema sözleşmesi + geçerli örnekler + `OWNERSHIP.toml` sahiplik tablosu.
- A1–A9 modül iskeletleri (typed stub'lar) + A10 testleri (`test_contracts`, `test_ownership`).
- Katkı altyapısı: CONTRIBUTING, PR/issue şablonları, geliştirme kurulum betikleri.
