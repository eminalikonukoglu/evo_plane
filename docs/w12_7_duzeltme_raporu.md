# W12.7 — KAPI 3 Güvenlik Onarımı (Codesign Trust, Göbek İnişi Flare ve Dayanıklı Sentez)

Tarih: 2026-12-29 · Dal: `w12-onarim` · Taban: `6bf2694` (W12.7 kaynak + testler: `e0232e7` A3/A2
düzeltmeleri, `6bf2694` A4 pin güncellemeleri ve tam paket)
Rol: **A5** (doküman / entegrasyon) · Durum: **KAPI 3 seed 47 (w12-v2) GEÇTİ: 13/20 = %65 ≥ %50**
(`artifacts\w12_gate3_seed47_w127\w12_report.json`; aynı tohum, aynı eşikler — w126 1/20 = %5
KALDI). **KAPI 4 KALDI (son denetim 9002 — üçüncü kez; 9000, 9001 geçersiz):**
`gate4_passed=false` (`artifacts\w12_gate4_w127_s43\w12_acceptance.json`) — güvenlik vetosu
`inis_g_ihlali` (p90 3,044 G > 3,0) ve performans `fuel_rel_delta=-0.0131` (gereken ≤ −0,05;
−%1,31 vs −%5). Eşikler değiştirilmedi; **sürüm 0.20.0 yok**, README iddia düzeltmeleri ve `main`
birleştirmesi yok; 9002 havuzu yeniden kullanılmaz (yeni koşu ancak yeni bir plan kararıyla).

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

## 6. D4 / KAPI 4 — KALDI (son denetim 9002, üçüncü kez)

**Sonuç: `gate4_passed=false` — KAPI 4 KALDI.** Ölçüm: `artifacts\w12_gate4_w127_s43\w12_acceptance.json`
(`schema="w12_acceptance/1"`, `seed=9002`, `count=100`, `workers=24`, `score_version="w12-v2"`,
`generated_at=2026-12-29T19:09:21+00:00`, `out_root="artifacts\w12_gate4_w127_s43\acceptance"`).
**Son denetim üçüncü kez koşuldu (9000, 9001, 9002):** 9000 (2026-12-25) hatalı/terfisiz D4
içindi, 9001 (2026-12-28) w12-v1 çağı + A1 öncesi + tek motor içindi; ikisi de geçersizdir, 9002
taze tohumdur. D4 kökleri: `artifacts\w12_gate4_w127_s43` (seed 43) ve
`artifacts\w12_gate4_w127_s44` (seed 44).

**`failures` (aynen iki satır):**
- `güvenlik: şampiyon tabana karşı veto aldı: inis_g_ihlali`
- `performans: mil başına yakıt düşüşü yetersiz: fuel_rel_delta=-0.0131 (gereken ≤ -0.05; en az %5 düşük)`

**D4 evrim koşuları (2×20 nesil, 20'lik havuz, `--workers 12`):**

| Evrim | Nesil / hata | Uçuş | Güvenlik | Gövde | Süre | Şampiyon / terfi |
|---|---|---|---|---|---|---|
| seed 43 `artifacts\w12_gate4_w127_s43` | 20/20, `errors=[]` | 8720/8720 (`base 2000, fair 1600, atıf 400, ön eleme 3720, onay 1000`) | 74/80 = %92,5 | 81 | 12 960,57 s | **`g001-c01`** (gen 1; empty 6230,83 kg; fp `714898b2ee14…`); tek terfi gen 1 (confirm seed 5015, `fuel_rel_delta=-0.00917`, CI [−0.04424, −0.02826], n=250); gen 18 `g018-c09` promising → held |
| seed 44 `artifacts\w12_gate4_w127_s44` | 20/20, `errors=[]` | 12 728/12 728 (`base 2000, fair 1600, atıf 400, ön eleme 3228, onay 5500`) | 64/80 = %80,0 | 81 | 16 014,87 s | **`g013-c08`** (gen 13; empty 6349,19 kg; fp `a45960301d0d…`); terfiler gen 9 `g009-c00` (confirm 5137, −%0,973) ve gen 13 `g013-c08` (confirm 5197, −%2,197) |

**Config özeti (seed 9002, 100 uçuş/config, aynı havuz):**

| Config | full | partial | failure | full_rate | Kaza | HL | G p90 | \|td\| med. kt | Yakıt med. kg/nm |
|---|---|---|---|---|---|---|---|---|---|
| baseline (2×76000 taban + DEFAULT AP) | 87 | 10 | 3 | 0.87 | 0 | 3 | 3.3317 | 55.695 | 3.8755 |
| champion (s43 şampiyonu `g001-c01`: gövde + AP) | 98 | 0 | 2 | 0.98 | 0 | 2 | 3.044 | 8.93 | 3.8279 |
| champion_airframe_only (şampiyon gövde + DEFAULT AP) | 87 | 11 | 2 | 0.87 | 0 | 2 | 3.0777 | 58.12 | 3.8636 |
| second_champion (s44 şampiyonu `g013-c08`) | 100 | 0 | 0 | 1.00 | 0 | 0 | 2.5786 | 11.69 | 3.7579 |

**Kriterler:**
- **Güvenlik: KALDI** — `full_rate_ok=true`: **98/100 = 0.98 ≥ 0.97** (infra 0; baseline
  **87/100 = 0.87**) ancak
  `evaluate_safety(champion, baseline)` veto **`inis_g_ihlali`**: aday p90 **3.044 G > 3.0**
  mutlak eşik (incumbent p90 3.3317, `relative_above=false`). Diğer kontroller ok: kaza 0 vs 0,
  sert iniş 2 vs 3 (delta −1, ihlal yok), temas hızı 8.93 vs 55.695 kt, temas 100/100 vs 90/100.
- **Performans: KALDI** — `fuel_rel_delta=-0.01314` (gereken ≤ −0.05; **−%1,31 vs −%5**),
  `fuel_ci95=[-0.05688, -0.04373]` (`ci_ok=true`), `fuel_delta_kg_per_nm=-0.05027`, `n_pairs=100`,
  `n_fuel_pairs=85`; medyan **3.8279 vs 3.8755 kg/nm**; `decision="held"` (güvenlik vetosu).
- **Birlikte tasarım: GEÇTİ** — şampiyon vs `champion_airframe_only`: medyan **3.82791 vs
  3.86361** (`fuel_rel_delta_vs_airframe_only=-0.005258`, CI [−0.02256, −0.01735]); full_rate
  0.98 vs 0.87; kaza 0=0; HL 2=2 → `ok=true`.
- **Tekrarlanabilirlik: GEÇTİ** — second champion (`g013-c08`) vs baseline: `fuel_rel_delta=-0.03604`,
  CI [−0.14222, −0.13364] < 0, `fuel_delta_kg_per_nm=-0.13791`, medyan **3.7579 vs 3.8755**;
  full_rate **1.00 (100/100)**; `safety_ok=true` (vetoes []); `ok=true`; `decision="need_more"`
  (n=100 < 250).
- **KAPI 4 kapısı: KALDI (`gate4_passed=false`).**

**Plan kuralı:** "Şart tutmazsa rapor bunu açıkça yazar, eşik sonradan gevşetilmez" → eşikler
değiştirilmedi; **sürüm 0.20.0 yok, `main` birleştirmesi yok, kök README iddia düzeltmeleri yok**;
9002 havuzu yeniden kullanılmaz (yeni koşu ancak yeni bir plan kararıyla).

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
4. **`_EG_START p3_theta_min_rad = −0,20` başlangıcı 44+145 havuzu ve 5 tohumda (1040–1044)
   doğrulandı; KAPI 4 kabul havuzları artık ölçüldü:** D4 s43/s44 ve 9002'nin 100'lük havuzu
   §6'dadır. Ölçüm performans şartını karşılamadı (`fuel_rel_delta=-0.0131`, gereken ≤ −0,05);
   eşikler gevşetilmedi, w127 KAPI 3 sonucu aynı tohum ve aynı eşiklerle alındı.
5. **KAPI 4 KALDI (son denetim 9002, üçüncü kez):** performans **−%1,31 vs −%5** hedefi
   (medyan 3.8279 vs 3.8755 kg/nm; GA [−0.05688, −0.04373] sıfırın altında olsa da büyüklük
   yetersiz); güvenlik **p90 3.044 G > 3.0** mutlak eşiği nedeniyle `inis_g_ihlali` vetosu
   (full_rate 98/100 = 0.98 ≥ 0.97 olmasına rağmen). **Birlikte tasarım GEÇTİ** (şampiyon 3.8279
   vs gövde-yalnız 3.8636 kg/nm; full_rate 0.98 vs 0.87; HL 2=2), **tekrarlanabilirlik GEÇTİ**
   (ikinci şampiyon `g013-c08` 100/100, −%3,60, GA [−0.14222, −0.13364]). Bu sonuçla sürüm
   0.20.0, README iddia düzeltmeleri ve `main` birleştirmesi **yapılmadı**; 9002 havuzu kullanıldı,
   yeniden kullanılmaz (yeni koşu ancak yeni bir plan kararıyla).
6. **D4 gözlemleri:** s43 şampiyonu `g001-c01` gen 1'de tek terfiyle oluştu (gen 18 `g018-c09`
   promising → held); s44 şampiyonu `g013-c08` gen 13'te (gen 9 `g009-c00` ve gen 13
   `g013-c08` terfileri). D4 s43 güvenlik 74/80 = %92,5, s44 64/80 = %80,0; 9002'de şampiyonun
   `inis_g_ihlali` vetosu ve performans eksiğinin dışında diğer güvenlik kontrolleri (kaza 0,
   sert iniş 2 vs 3, temas hızı 8,93 vs 55,695 kt) ve tekrarlanabilirlik sağlamdı.
