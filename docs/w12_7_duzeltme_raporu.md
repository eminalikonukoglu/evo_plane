# W12.7 — KAPI 3 Güvenlik Onarımı (Codesign Trust, Göbek İnişi Flare ve Dayanıklı Sentez)

Tarih: 2026-12-29 · Dal: `w12-onarim` · Taban: `6bf2694` (W12.7 kaynak + testler: `e0232e7` A3/A2
düzeltmeleri, `6bf2694` A4 pin güncellemeleri ve tam paket)
Rol: **A5** (doküman / entegrasyon) · Durum: **KAPI 3 seed 47 (w12-v2) GEÇTİ: 13/20 = %65 ≥ %50**
(`artifacts\w12_gate3_seed47_w127\w12_report.json`; aynı tohum, aynı eşikler — w126 1/20 = %5
KALDI). D4 1./2. evrim koşuları (`artifacts\w12_gate4_w127_s43`, `artifacts\w12_gate4_w127_s44`)
**şu an koşuyor**; son denetim **9002** (üçüncü kez) henüz yapılmadı — **KAPI 4 beklemede (yer
tutucu)**. Eşikler değiştirilmedi; sürüm 0.20.0, README iddia düzeltmeleri ve `main` birleştirmesi
yapılmadı.

## 1. KAPI 3 seed 47 — w126 → w127 karşılaştırması

| Ölçüt | w126 (`artifacts\w12_gate3_seed47_w126`) | w127 (`artifacts\w12_gate3_seed47_w127`) |
|---|---|---|
| Nesil / hata | 5/5 nesil, `failed=0`, `errors=[]` | **5/5 nesil, `failed=0`, `errors=[]`** |
| Uçuş bütçesi | 2328/2328 (`base 500, fair 400, atıf 100, ön eleme 828, onay 500`) | **4256/4256** (`base 500, fair 400, atıf 100, ön eleme 756, onay 2500`) |
| Farklı uçan gövde | 21 | **21** |
| **Güvenlik geçen finalist** | **1/20 = %5,0 < %50 → KALDI** | **13/20 = %65,0 ≥ %50 → GEÇTİ** |
| Terfi | 0 (şampiyon gen 0 tabanı, 6400 kg) | **2** (gen 1 `g001-c01`, gen 2 `g002-c04`) |
| Şampiyon | gen 0 tabanı, 6400 kg, fp `cb3cd636aed5…` | **`g002-c04`**, `empty_kg=6253,64`, fp `66ee016eb045…`, `autopilot_method="structured"` |
| `safety_pass_rate` | 0,05 | **0,65** |
| Süre | 2805,0 s | **3129,85 s** (5 nesil: 495,1 / 523,7 / 566,2 / 1072,5 / 471,9 s) |
| Durum | KALDI (tarihsel) | **GEÇTİ** (`stopped_reason="completed"`) |

**w127 nesil özeti:** gen 0 `g000-c04` `held` (promising); gen 1 `g001-c01` **`promoted`**;
gen 2 `g002-c04` **`promoted`** (şampiyon); gen 3 `g003-c10` `held` (promising); gen 4 `held`
(promising yok). `w12_report.json`: `completed=5`, `failed=0`, `errors=[]`,
`flights_total=4256`, `distinct_airframes_flown=21`, `safety_pass_rate=0.65`, `elapsed_s=3129.85`,
`stopped_reason="completed"`.

**W12.7 öncesi durum (w126, aynı tohum ve eşikler):** güvenlik geçen finalist **1/20 = %5,0 < %50
→ KAPI 3 KALDI**; finalist değerlendirme uçuşları 301/400 tam (%75,3); 99 başarısız uçuşun
dağılımı flap_gear@approach 21, none@cruise 15, engine@climb 14, sensor_noise@approach 8,
flap_gear@landing 7, engine@takeoff 6, cg_shift@cruise 5, engine@cruise 4, engine@approach 4,
diğer 15; vetolar `inis_g_ihlali` 18, `hard_landing_artisi` 16, `temas_hizi_hatasi` 9,
`crash_artisi` 5. Tanı: taban gövde için sentezlenen tek AP dürüst arıza senaryolarında CMA ile
mutasyona uğramış aday gövdelerde taşınmıyordu; ayrıca codesign Opti adayı hedef (gen)
noktasından gereksiz uzaklaşıyordu.

## 2. Kök neden

1. **Codesign Opti drifti (A3):** doğrusal yakıt vekili her tasarım değişkenini güven bölgesi
   sınırına itiyordu. Hiç mutasyon yokken (`genes=taban`) bile Opti 9 koordineli delta üretip P0
   gövdesini **17/20 güvensiz** yapıyordu; `camber +0,005` tek başına taban gövdeyi bozuyordu
   (kamber güven bölgesi ±0,005 idi).
2. **Göbek inişi (gear-up, `flap_gear` arızası) flare'ı (A2):** takım yukarı kilitliyken W12
   flare PI'si trim referansı üzerine binip süzülüyor, aday gövdelerde 2–5 m/s temas batışı /
   float üretiyordu (w126'da flap_gear@approach 21 + flap_gear@landing 7 başarısız uçuş).
3. **Ağır / tek motorlu inişler ve engine-out marjları (A2):** ağır (~12 000 kg) ve tek motorlu
   inişlerde hız düşüp F16 FBW alfa sınırlayıcısı flare yetkisini kısıyor; itki açığı flare
   başarısını ve temas batışını bozuyordu. A2'nin taban gövdeye özel koordinat inişi hamleleri
   (p3 −0,35, p4 margin 170/215, flare ayarları) taban gövde ayar havuzunda amacı düşürse de aday
   gövde ailesinde iniş güvenliğini bozuyordu (w126 finalist 20 gövde: sabit başlangıç 13/20 iken
   hamleli sentez 7/20).

## 3. A3 — `airframe/codesign.py`

- **`camber` Opti değişkeni DEĞİL:** hedef (gen) değerinde sabit tutulur; `_OPT_SHAPE_VARS` 7
  değişken (`wingspan_m`, `wing_area_m2`, `taper`, `tip_twist_deg`, `sweep_deg`,
  `tail_volume_ratio`, `thickness`), `camber` `_FD_ABS` sonlu fark listesinde yok.
- **Güven bölgesi yarıya indirildi:** `_TRUST_REL = {"wingspan_m": 0.01, "wing_area_m2": 0.01}`
  (b/S ±%1; önce ±%2); `_TRUST_ABS`: `taper 0.015`, `tip_twist_deg 0.25`, `sweep_deg 0.5`,
  `tail_volume_ratio 0.025`, `cg_fraction 0.005`, `thickness 0.0025` (önce sırasıyla
  0,03 / 0,5° / 1° / 0,05 / 0,01 / 0,005; kamber ±0,005 kaldırıldı).
- **Etki:** yeni kodla P0 gövdesi **20/20 güvenli**, yakıt **3,8813 kg/nm** (taban 3,9071'e göre
  **−%0,66**). Geriye dönük: w126'nın 20 finalisti yeni codesign gövdeleriyle **1/20 → 6/20
  (%30)** güvenli.

## 4. A2 — `px4_twin/controller.py` ve `px4_twin/synthesis.py`

**Controller (opt-in, varsayılan 0 = eski davranış bayt-eşit):**
- Yeni EG anahtarları: `gear_up_flare_td_sink_fps` (göbek inişi hedef temas batışı, ft/s) ve
  `flare_thr_sink_kp` (flare'da batış fazlasına gaz desteği, gaz/(ft/s)); `_EG_DEFAULTS`
  **41 → 43**.
- **Göbek inişi (gear-up) flare yasası:** latch anında theta_s trim referansı dondurulur
  (`_flare_theta_ff`), hedef temas batışı `gear_up_flare_td_sink_fps`, hold-off kapalı; flare gaz
  desteği `flare_thr_sink_kp · max(0, err − 0,5)` yalnız AGL ≤ `flare_sched_agl_ft` iken; gear
  flare'da speedbrake = 1.0.

**Synthesis:**
- `_EG_START["p3_theta_min_rad"]` **−0,05 → −0,20** (orta nokta: W12.6'nın sığ dalışı yüksek
  kaldırmalı/düşük sürüklemeli aday gövdelerde geç/hızlı finâle, DEFAULT −0,35 ise eski w126
  gövdelerinde sert iniş üretiyordu). Başlangıç EG diğer değerleri: `low_speed_thr_kp=0`,
  `p4_margin_lo/hi=15/15`, `sb_off=200`, `xtk_bank_limit_rad=0.40`.
- **`_EG_FIXED_START = {"gear_up_flare_td_sink_fps": 1.5, "flare_thr_sink_kp": 0.075}`**
  (aranmayan sabit başlangıçlar; başlangıç EG 26 anahtar).
- **`_ROBUST_LOOP_ID = "rate_pi+flare_hddot"`**; **`_PARAM_SEARCH_ENABLED = False`** (taban
  gövdeye özel koordinat inişi ve LQR seçimi kapalı; yapı araması yalnız `[base,
  rate_pi+flare_hddot]` — 20 uçuş çağrısı + stage2 10 LQR çağrısı `selected=False`). Sentez
  ~66 s/tohum.
- `px4_twin.verification` **29/29 PASS**; `ruff check px4_twin` temiz.

**5 tohum KAPI 2 (2×76000 taban, gerçek arızalar, w12-v2, 44+145):**

| Tohum | Kapı (40 uçuş, eşik 38/40) | Resmî rota yakıtı (DEFAULT'a göre) | Yapı |
|---|---|---|---|
| 1040 | **40/40** | **−%0,7191** | `rate_pi+flare_hddot` |
| 1041 | **40/40** | **−%0,7191** | `rate_pi+flare_hddot` |
| 1042 | **40/40** | **−%0,7191** | `rate_pi+flare_hddot` |
| 1043 | **40/40** | **−%0,7191** | `rate_pi+flare_hddot` |
| 1044 | **40/40** | **−%0,7191** | `rate_pi+flare_hddot` |

- **5/5 tohum 44+145 kapısı 40/40** (önceki W12.6: 40/39/39/40/40); resmî rota yakıtı DEFAULT'a
  göre **−%0,7191 × 5** (önceki −%0,57…−%0,87).
- Referans DEFAULT: 35/40, sabit-rota 3,71809 kg/nm, |td| 53,63 kt, G iniş p90 3,070; sentezli
  AP'ler: |td| 9,34 kt, G iniş p90 2,367.
- **Gövde setleri (w126 finalist 20 gövde):** eski codesign gövdeleri **13/20**, yeni codesign
  gövdeleri **10/20** güvenli (W12.6 w126 finalistleri yeni codesign gövdeleriyle 6/20 = %30 idi).

## 5. A4 — testler ve doğrulama

- **Güncellenen pinler (`6bf2694`):** `_EG_DEFAULTS` 43, `energy_guidance` 44 anahtar,
  `_EG_START` `p3_theta_min_rad −0,20`, `stage1` davranış pinleri
  (`loop_search.candidates=[base, rate_pi+flare_hddot]`, `accepted_moves=[]`, `flight_calls=20`
  + stage2 10 LQR `selected=False`), codesign güven bölgesi/kamber sim regresyonu
  (`test_sim_w127_design_deltas_exclude_camber_and_fit_trust_region`).
- **Tam paket:** **2183 passed in 801,89 s**; `ruff check .` temiz.
- **Görevli koşular (W12.7):** `px4_twin.verification` 29/29 PASS; `ruff check px4_twin` temiz;
  5 tohum sentez + kapı + yakıt doğrulaması yapıldı (süre ~66 s/tohum).

## 6. D4 / KAPI 4 — yer tutucu (D4 koşuyor, 9002 beklemede)

- **D4 1. evrim:** `artifacts\w12_gate4_w127_s43` — `run-gens --strategy w12 --n 20 --count 20
  --seed 43 --max-minutes 0 --workers 12`; **şu an koşuyor** (sunucu yeniden başlaması sonrası
  29 Aralık ~17:37'de temiz köklerle yeniden başlatıldı).
- **D4 2. evrim:** `artifacts\w12_gate4_w127_s44` — aynı komut `--seed 44`; **şu an koşuyor**.
- **Son denetim (henüz yapılmadı — taze tohum 9002, üçüncü kez; 9000/9001 geçersiz):**
  `scripts\w12_acceptance.py --run-root artifacts\w12_gate4_w127_s43 --second-run-root
  artifacts\w12_gate4_w127_s44 --seed 9002 --count 100 --workers 24 --json
  artifacts\w12_gate4_w127_s43\w12_acceptance.json`

| Ölçüt | W12.7 ölçümü | Durum |
|---|---|---|
| KAPI 3 (seed 47, w12-v2) | 5/5 nesil, 0 hata, 4256 uçuş, 21 gövde; **güvenlik 13/20 = %65** | **GEÇTİ** |
| D4 1. evrim (seed 43) | — | **koşuyor** |
| D4 2. evrim (seed 44) | — | **koşuyor** |
| KAPI 4 güvenlik / performans / birlikte tasarım / tekrarlanabilirlik | **BEKLENİYOR** | yer tutucu |
| KAPI 4 kapısı (9002) | **BEKLENİYOR — son denetim yapılmadı** | yer tutucu |

Eşikler değişmedi: KAPI 4 performans `fuel_rel_delta ≤ −%0,05` + GA üst < 0; güvenlik
`full_rate ≥ %97/100` + `evaluate_safety.ok`; birlikte tasarım şampiyon < `champion_airframe_only`
(+ güvenlik); tekrarlanabilirlik ikinci şampiyon tabanı geçer; KAPI 3 güvenlik ≥ %50; ara kapı
38/40.

## 7. Dürüst notlar / riskler

1. **Sentez araması donduruldu (`_PARAM_SEARCH_ENABLED=False`):** taban gövdeye özel koordinat
   inişi ve LQR seçimi kapalı; yalnız iki yapı (`base`, `rate_pi+flare_hddot`) denenip dayanıklı
   yapı sabit başlangıç değerleriyle seçiliyor. Bu, aday gövde ailesinde güvenliği koruyan bilinçli
   bir sadeleştirmedir; karşılığında taban gövdede parametre ince ayarı ve LQR yolu yoktur.
2. **İki gövde seti arasında ödünleşim:** w127 ayarları w126 finalistlerinin **eski codesign
   gövdelerinde 13/20**, **yeni codesign gövdelerinde 10/20** güvenli sonuç veriyor. `flare_thr_sink_kp
   = 0,075` de aynı ödünleşimin parçasıdır: ağır/tek motorlu inişlerde gaz desteği sağlar, ancak
   tek bir değer iki gövde setinde eşit kazanç vermez. Yeni codesign gövdelerinde güvenlik
   %50'nin üzerinde olsa da eski sete göre daha kırılgandır.
3. **Kalan güvenlik açıkları:** güvenlik geçen finalist 13/20'dir; 7 finalist hâlâ güvenlik
   dışıdır. Özellikle **gen1/gen2 adaylarında ağır tek-motorlu inişler** risk olarak duruyor;
   `engine`/`flap_gear` kombinasyonları ve yüksek kütleli inişler bu turda tamamen kapanmadı.
4. **`_EG_START p3_theta_min_rad = −0,20` yalnız 44+145 havuzu ve 5 tohumda (1040–1044) ölçüldü.**
   KAPI 4'ün 250/500 onay havuzları, 100'lük kabul havuzu ve 9002 son denetimi bu ayarlarla
   henüz ölçülmedi; D4 koşuları ve 9002 bu ölçümü verecek. Eşikler gevşetilmedi; w127 KAPI 3
   sonucu aynı tohum ve aynı eşiklerle alındı.
5. **KAPI 4 henüz yok:** w126 KAPI 3 KALDI kaydı tarihseldir; W12.7 düzeltmeleriyle aynı tohumda
   güvenlik %5 → %65 oldu, ancak bu KAPI 4'ün performans/birlikte tasarım/tekrarlanabilirlik
   ölçütlerini garanti etmez. D4 ve 9002 tamamlanmadan sürüm 0.20.0, README iddia düzeltmeleri ve
   `main` birleştirmesi yapılmayacaktır.
