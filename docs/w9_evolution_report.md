# W9 — 5 Ajanlı Düzeltme Dalgası, 30 Epokluk Evrim Koşusu (W9b) ve 3B Uçak Görünümü (2026-12-22, v0.17.0)

Kaynak veri: `artifacts/w9b_chain/` (30 epok; `run_generations_report.json`, `epoch_times.json`,
`artifacts/gen_events.jsonl`, `artifacts/genN_run/`), ilk koşu kalıntısı `artifacts/w9_chain/`,
HTML oynatıcı `artifacts/preview_w9b/index.html`. Önceki analiz: `docs/w8_evolution_analysis.md`.

## 1. Yönetici özeti

- W8 analizinin 10 mantık hatası **5 ajanla (B1–B5)** kapatıldı: 720 → 845 test
  (commit `b4a93c6`). Ardından ilk W9 koşusu (`w9_chain`) iki yeni kök neden ortaya
  çıkardı (aşağıda); ikisi de düzeltildi (`c6c88f5`) ve **W9b koşusu** yapıldı.
- **W9b (`run-gens --n 30 --count 20 --seed 43 --root artifacts/w9b_chain --max-minutes 180 --no-early-stop`):**
  **30/30 tamam, 0 hata, 52,0 dk** (ort **104,0 sn/epok**; min 49,1 / max 121,6 sn).
- **Tanım çeşitliliği:** **30/30 benzersiz tanım**, **0 tekrar** (W8: 30 koşumda 5 benzersiz,
  25 tekrar). Keşif rotasyonu 6 canlı hedefin tamamını 4–5 ziyaretle denedi; morf öneri döngüsü
  20 planform + 9 auto aday üretti.
- **Evrim kazancı:** **gen_002 promoted** — eşleştirilmiş (aynı seed-45 havuzu) skor
  **0,5063 → 0,5617**; tam başarı **%75 (taban) → %90** (kendi havuzunda 18/20, 2 partial, 0 kaza).
  Aynı-havuz doğrulaması: seed-45 havuzunda taban 13/20 → **şampiyon 18/20**; seed-43 havuzunda
  taban 15/20 → şampiyon 16/20 (ama 2 `hard_landing`, G 3,44 → skor ≈ eşit; aşağıda dürüst not).
- **Gradyan kanat bacağı ilk kez gerçekten çalıştı:** 6 nesilde (gen_001, 002, 006, 012, 018, 024)
  `optimize_wing` → `applied_gradient`; kanat açıklığı 9,96 → **14,00 m**, alan 27,87 → **29,65 m²**
  (şampiyona taşındı; `airframe_changed_fields` dolu).
- **Morf genleri uçuşa taşındı:** şampiyon `morph_genes = {camber 0, taper 0,9, tip_twist −1,2°}`
  (planform adımı); `auto` (camber 0,01) adaylarının hepsi elendi (ölçüm: camber sabit görev
  çizelgesinde uçağı fazla süzüyor).
- **Dürüst:** 28 adayın hiçbiri gen_002'yi geçemedi (plateau, `--no-early-stop` ile 30'a kadar koşuldu);
  adayların 20/27'sinde max G p99 > 3,0 (6,4–6,7'ye sıçrayan tapering/camber varyantları) —
  **max G ≤ 3,0 hedefi hâlâ sağlanmadı**, şampiyon sınırda (2,999). Tüm sonuçlar Tier-1 + tanım
  varyantı; Tier-2 yok.
- **3B uçak görünümü:** timelapse mesh paneli düz tel kafesten gölgeli yazılım renderer'ına
  dönüştürüldü (`2fde706`); `artifacts/preview_w9b/index.html` (30 nesil, 1571 KB) yeni görünümle
  üretildi ve headless Edge ile doğrulandı.
- **Test/sürüm:** 865 test passed, `ruff check .` temiz; `pyproject.toml`/`CITATION.cff` 0.17.0.

## 2. W8 bulguları → W9 düzeltmeleri (B1–B5) ve kapanış durumu

| # | W8 bulgusu (mantık hatası) | Ajan | Düzeltme (özet) | W9b'de gözlenen sonuç |
|---|---|---|---|---|
| 1 | Boost merdiveni etkisiz (ağırlık × boost → 1/peak normalize) | B2 | `AdaptiveActions.step_scale = boost`; ağırlık (0,1] göreli öncelik; apply katmanları `step_scale` (bant [0,25–4], tavan ±%40) | Boost ×1/×2/×3/×4 adaylarda farklı adımlar üretti (gen_003–012'de ×4 tavanı görüldü) |
| 2 | Deterministik aynı aday | B2 + koord. | Durgunlukta yön-çevirme + **keşif rotasyonu** (W9 düzeltmesi) + morf öneri döngüsü | 30/30 benzersiz tanım |
| 3 | Nesil başına farklı seed havuzu (CRN yok) | B3 | `paired=True`: şampiyon her turda adayla aynı havuzda (`incumbent_eval/`, `--no-paired` kapatır) | 28 eşleştirilmiş koşu; tüm kararlar aynı-havuz skorlarıyla |
| 4 | `max_g_p99` n=20'de maksimum | B3 | `robust_max_g` = üst-2 ortalaması (`max_g_robust`); `composite_score` onu kullanır | Tüm nesillerde `p99` ve `robust` birlikte raporlandı |
| 5 | Seçimde G başarıyı bastırıyor; tailstrike sabit +0,1 | B3 | G ağırlığı 0,3→0,2; tailstrike cezası yalnız `rate>0` iken | %90/tam, G ~3,0 aday (%100 değil) şampiyon oldu; G 6,6'lık %75 aday (gen_017) reddedildi |
| 6 | Airframe döngüsü kopuk (Tier-1 tanımı uçurmuyor; `_has_wing_target`; morf ayrı hat) | B1 + B2 + B5 | `aircraft_def` → `export_f16_variant` gerçekten yüklenir (def-hash önbellek); `wing.area`/`wing.structural_margin` → `optimize_wing` gradyan bacağı; `morph_genes` tanım→XML aero scaling→mesh | **Gradyan 6 kez çalıştı**; morf genleri şampiyonda; tanım bazlı varyant uçuşta |
| 7 | Aksiyon uzayı dar, held RCA'ları taşınmıyor | B2 + koord. | 6 canlı kazanç (roll/heading/yaw/throttle/flare kp, `fw_approach_speed_kt`) + `wing.area`, `landing_gear.height` keşif havuzu | Keşif: yaw/roll/heading/flare kp + wing.area + gear boyu — hepsi uygulandı; held RCA hafızası hâlâ yok |
| 8 | Plateau/erken duruş kaçınılmaz | B3 | Eşleştirilmiş skorlarla `plateau_check`; `--no-early-stop` | 1 promosyon; kalan 28 tur plateau kararıyla raporda |
| 9 | `wing.structural_margin` skipped → yanıltıcı "4/5" | B2 | `fate="applied_gradient"`, `actions_gradient`, `actions_skipped` yanıltmıyor | `wing.area` hedefli turlarda `applied_gradient` |
| 10 | Hep Tier-1 twin-real + stok f16; Tier-2 yok | B1 | Artık **tanım-bazlı varyant** uçuyor (stok değil) | Tier-2 hâlâ yok (açık) |
| Ek | `sensor_noise` >3 g işler; A5 hız yasası kapalı | B4 | VC law açık (pitch=glide yolu, gaz=rampalı yaklaşma-hız referansı, 140 kt taban); gürültü-farkındalıklı rate süzgeci (temiz uçuşta kapalı) | W7-90: 82 full / 5 partial / 3 fail; >3 g **14 → 1**; `sensor_noise` 18: 13 → 0 (>3 g) |

Ajan testleri (B1–B5 sonrası): `test_flight_variant` 21, `test_boost_steps` 27, `test_live_actions` 8,
`test_selection_w9` 10, `test_control_w9` 16, `test_morph_feedback` 28, `px4_twin.verification` 29/29;
toplam **845 passed**.

## 3. İlk W9 koşusu (`w9_chain`) ve iki yeni kök neden

B1'den sonra Tier-1 `gen0` tanımını (`jet_f16class_g000`: 6400 kg boş, 2×76000 N) gerçekten
uçurunca: `gen_000` **%30 full** (14/20 `no_touchdown_float`), tüm adaylar **%0 full** (20/20 float);
keşif döngüsü 8. nesilde periyot-4 kopyaya girdi (gen_008–016 = gen_004–007; boşa uçuşsuz tekrarlar).
17/30'da durduruldu ve kök nedenler ölçüldü:

1. **Sabit 760 sn görev sonu:** stok f16 bile `m43-000000`'de **758,92 sn**'de temas ediyordu (1 sn pay).
   Varyant tanım aynı anda 760 sn'de **94 ft AGL, −12 ft/s, 204 kt** alçalmadaydı → ~8 sn sonra
   güvenle inecekken görev bitiyordu. Ayrıştırma: varyant/stok × VC açık/kapalı → varyant 2/3 float,
   stok 3/3 full; VC bayrağı etkisiz.
2. **Camber etkisi:** 8 senaryoluk izolasyon — yalnız camber 0,01 (ΔCL0 ≈ +0,12): 6 partial + 2 failure,
   hiç temas yok (760 sn'de 3.434 ft AGL); yalnız planform (taper 0,9 + twist −1,2°): **7/8 full**
   (taban 6/8); yalnız taper veya twist beraberinde. Yani `morph_step`'in `auto` adımı sabit görev
   çizelgesiyle uyumsuzdu ve her adaya aynı adım uygulandığı için hiçbir aday şampiyonu geçemiyordu.

### Düzeltmeler (`c6c88f5`)

| Düzeltme | Yer | Ölçüm |
|---|---|---|
| **İniş ek süresi:** `LANDING_GRACE_S=30 sn`, `LANDING_GRACE_MAX_AGL_FT=500 ft`, `_landing_grace_active` (faz 5, GA/temas/kaza yok, AGL ≤ 500 ft, hdot < 0); faz 5'te kalır; `t < 760` uçuşlar bayt-bayt aynı | `runner_jsbsim/flight.py` | gen0 varyantı **6/20 → 15/20 full** (10 temas 760+ sn'de); stok **19/20 full** (değişmedi) |
| **Keşif rotasyonu:** `exploration_actions(slot)`; 6 canlı hedef (yaw/roll/heading/flare kp, `wing.area`, `landing_gear.height`), yön+3 ağırlık (0,35/0,55/0,75), **36 slot**; `multigen` `exploration_round = nesil − 2` geçirir | `metrics/strategy.py`, `orchestrator/run0.py`, `orchestrator/multigen.py` | W9b probe: gen_001 %100 ile şampiyon; gen_002–005 farklı tanımlar; W9b: 28 keşif slotu, 0 tekrar |
| **Morf öneri döngüsü:** `morph_step(..., proposal="auto"|"planform"|"airfoil")` (varsayılan `auto` = eski davranış); `MORPH_PROPOSAL_CYCLE=("planform","planform","auto")`; `evolve_generation` morf turu = `nesil − 1` | `airframe/morphology.py`, `orchestrator/run0.py` | gen_001 planform → şampiyon; `auto` adayları (camber) hep elendi |

Test: `tests/test_w9_fixes.py` (12) + `test_multigen` dedup testi keşif rotasyonundan izole edildi
(`EXPLORATION_START_GENERATION=99`, sabit morf önerisi) → **857 passed**, ruff temiz.

## 4. W9b koşusu

Kurulum: `run-gens --n 30 --count 20 --seed 43 --root artifacts/w9b_chain --max-minutes 180 --no-early-stop`
(5 işçi, `use_twin_commands=True`, paired; base gen_000 twin-real). Bütçe 180 dk; kullanılan 52,0 dk.

### 4.1 Nesil tablosu (tam)

| Gen | Tam % | max G p99 | Sağlam G | Skor | Eşl. şampiyon | Karar | Keşif (slot) | Morf |
|---|---|---|---|---|---|---|---|---|
| gen_000 | %75 (15/20) | 3,153 | 2,810 | 0,5112 | — | taban | — | — |
| gen_001 | %70 | 2,956 | 2,880 | 0,4483 | 0,4993 | held | — | planform |
| gen_002 | %90 | 2,999 | 2,950 | 0,5617 | 0,5063 | **promoted** | yaw #0 (INC 0.35) | planform |
| gen_003 | %30 | 2,620 | 2,567 | 0,4078 | 0,5573 | held | roll #1 (INC 0.35) | auto |
| gen_004 | %55 | 6,661 | 6,571 | 0,2647 | 0,5867 | held | head #2 (INC 0.35) | planform |
| gen_005 | %40 | 5,893 | 4,505 | 0,1618 | 0,5242 | held | flare #3 (INC 0.35) | planform |
| gen_006 | %40 | 2,741 | 2,654 | 0,4321 | 0,4412 | held | wing.area #4 (INC 0.35) | auto |
| gen_007 | %10 | 6,625 | 6,605 | 0,1912 | 0,5529 | held | gear #5 (INC 0.35) | planform |
| gen_008 | %40 | 6,564 | 6,497 | 0,2206 | 0,4412 | held | yaw #6 (DEC 0.55) | planform |
| gen_009 | %25 | 2,867 | 2,773 | 0,3222 | 0,5233 | held | roll #7 (DEC 0.55) | auto |
| gen_010 | %25 | 6,428 | 6,385 | 0,0735 | 0,5617 | held | head #8 (DEC 0.55) | planform |
| gen_011 | %20 | 6,551 | 6,515 | 0,1471 | 0,5566 | held | flare #9 (DEC 0.55) | planform |
| gen_012 | %30 | 2,633 | 2,561 | 0,3494 | 0,5669 | held | wing.area #10 (DEC 0.55) | auto |
| gen_013 | %55 | 6,545 | 6,488 | 0,3088 | 0,5439 | held | gear #11 (DEC 0.55) | planform |
| gen_014 | %35 | 6,485 | 6,457 | 0,2059 | 0,5695 | held | yaw #12 (INC 0.75) | planform |
| gen_015 | %40 | 2,646 | 2,527 | 0,4396 | 0,5744 | held | roll #13 (INC 0.75) | auto |
| gen_016 | %35 | 6,665 | 5,023 | 0,1471 | 0,5573 | held | head #14 (INC 0.75) | planform |
| gen_017 | %75 | 6,546 | 4,579 | 0,3824 | 0,5166 | held | flare #15 (INC 0.75) | planform |
| gen_018 | %30 | 2,696 | 2,687 | 0,4008 | 0,5510 | held | wing.area #16 (INC 0.75) | auto |
| gen_019 | %0 | 6,583 | 6,511 | 0,1618 | 0,5520 | held | gear #17 (INC 0.75) | planform |
| gen_020 | %60 | 6,731 | 6,581 | 0,3382 | 0,3971 | held | yaw #18 (DEC 0.35) | planform |
| gen_021 | %40 | 2,754 | 2,638 | 0,4331 | 0,5720 | held | roll #19 (DEC 0.35) | auto |
| gen_022 | %40 | 6,695 | 6,692 | 0,2353 | 0,4118 | held | head #20 (DEC 0.35) | planform |
| gen_023 | %55 | 6,650 | 6,436 | 0,3235 | 0,5720 | held | flare #21 (DEC 0.35) | planform |
| gen_024 | %50 | 3,528 | 3,154 | 0,4230 | 0,5758 | held | wing.area #22 (DEC 0.35) | auto |
| gen_025 | %65 | 6,544 | 6,502 | 0,3529 | 0,5168 | held | gear #23 (DEC 0.35) | planform |
| gen_026 | %65 | 6,523 | 6,502 | 0,3529 | 0,4951 | held | yaw #24 (INC 0.55) | planform |
| gen_027 | %30 | 3,600 | 3,180 | 0,3611 | 0,5338 | held | roll #25 (INC 0.55) | auto |
| gen_028 | %55 | 6,657 | 6,655 | 0,3235 | 0,5867 | held | head #26 (INC 0.55) | planform |
| gen_029 | %75 | 6,552 | 6,546 | 0,3824 | 0,5313 | held | flare #27 (INC 0.55) | planform |

Not: `wing.area` keşif slotu (4, 10, 16, 22) her seferinde gradyan bacağını tetikledi
(`applied_gradient`, 5–6 iterasyon, 0,2–2,1% iyileşme); gen_001/002'nin `wing.area`'sı RCA'dan
geldi (9 iterasyon, %42,5–42,9 iyileşme, 1,2 sn → kanat 14,0 m / 29,65 m²).

### 4.2 Şampiyon gen_002

| Alan | Değer |
|---|---|
| Skor | 0,5617 (promosyon, seed-45 havuzu) → zincir sonu rapor skoru 0,5313 (gen_029 havuzunda son eşleştirilmiş koşu) |
| Kendi koşumu | **18/20 full (%90)**, 2 partial (`no_touchdown_float`), 0 failure; max G **2,999**; sağlam G 2,950 |
| Aksiyonlar (7 uygulandı, 0 atlandı) | `throttle_pid.kp` w=1,0: `fw_throttle_kp` 0,4→0,48 · `fw.approach_speed_kt` 150→123 · `approach.speed_margin_kt` +9 kt ve `profile.approach_speed` −9 kt (net 0) · `flare.speed_law_block` · `wing.area` → gradyan (27,87→29,65 m², açıklık 14,0 m) · `yaw_pid.kp` (keşif #0): `fw_yaw_rate_kp` 0,5→0,535 |
| `morph_genes` | `{camber 0, camber_pos 0,4, thickness 0,12, taper 0,9, tip_twist_deg −1,2}` (planform adımı) |
| Geometri | wingspan **13,99999… m**, wing_area **29,6488 m²**, sweep 40°, gear_height 2,05 m, cg_fraction 0,31 |
| Oynatıcı | `artifacts/preview_w9b/index.html` — gen_002 çipi (3B panelde geniş kanat + taper 0,9 / burulma −1,2° bilgisi) |

### 4.3 Aynı-havuz karşılaştırması (şampiyon vs taban)

| Havuz | Taban gen_000 | Şampiyon gen_002 | Not |
|---|---|---|---|
| seed-45 (gen_002 havuzu) | 13/20 full (%65), 0 fail, max G 2,752 | **18/20 full (%90)**, 0 fail, max G 2,999 | +5 full; eşleştirilmiş skor 0,5063 → 0,5617 |
| seed-43 (gen_000 havuzu) | 15/20 full (%75), 1 fail, max G 3,153 | 16/20 full (%80), **2 fail (`hard_landing`)**, max G 3,439 | G cezası: skor ≈ 0,4506 vs 0,4524 (neredeyse eşit) — şampiyon her havuzda üstün değil |
| gen_003–029 havuzları (27 tur) | — | eşleştirilmiş şampiyon skoru: ort 0,5322, medyan 0,5520, aralık 0,3971–0,5867 | aday skoru ort 0,3016, en iyi 0,4396 (gen_015) |

### 4.4 Keşif, morf, gradyan, seçim kanıtları

- **Keşif:** 28 slot (gen_002–029) → 6 hedef × 4–5 ziyaret; ziyaret döngüsü: INC 0,35 → DEC 0,55 →
  INC 0,75 → DEC 0,35 → INC 0,55. `yaw/roll/heading/flare_pid.kp` keşif aksiyonlarının tümü
  `applied`; `wing.area` 4/4 kez `applied_gradient`; `landing_gear.height` 4/4 `applied`
  (`airframe_changed_fields` = `geometry.gear_height_m`).
- **Morf:** 29 adayın 29'unda `morph_optimizer.ran=True`; planform 20, auto 9. Planform adım 1
  (taper 0,9 / twist −1,2°) gen_001 ve gen_002'de uygulandı, **gen_002 ile şampiyona taşındı**.
  Planform adım 2 (taper 0,8 / twist −2,4°) ve auto (camber 0,01 + taper 0,8) adayları hep daha kötü
  skor aldı (gen_003'ten sonra tüm adaylar şampiyondan 2. adımı alıyor).
- **Gradyan:** 6 koşum (yukarıda); `optimize_wing` maliyeti 0,1–2,0 sn (epoch süresine küçük etki).
- **Seçim:** 29 turun 28'i eşleştirilmiş (paired) koşu; 1 promosyon, 28 held; duplicate yok.
  Yüksek G'li adaylar (p99 6,4–6,7; gen_017 ve gen_029 %75 tam ama G 6,5) skorla elendi.
  Plateau: son 3 nesil (gen_027→029) net iyileşme 0 → `plateau`; `--no-early-stop` ile 30/30 koşuldu.
- **Süreler:** `epoch_times.json` 30 epok, toplam 3138,5 sn (52,3 dk); ilk epok 49,1 sn (tek koşu),
  sonrakiler 97–117 sn (aday + eşleştirilmiş şampiyon; `paired_wall_s` ~48–50 sn). W8 ortalaması 44,4 sn idi;
  artış paired koşunun (×2 uçuş), tanım varyantı yükleme ve morph/gradyan maliyetinin toplamı.
- **Koşu geneli (30 aday koşumu × 20 = 600 uçuş):** 271 full, 250 partial, 79 failure;
  nedenler: `no_touchdown_float` 145, `goaround_abort` 105, `shear_energy_unmanaged` 45, `crash` 17,
  `hard_landing` 2.

### 4.5 W8 → W9b karşılaştırması

| Ölçüt | W8 (`w8_chain`) | W9b (`w9b_chain`) |
|---|---|---|
| Süre / epok | 22,4 dk / 44,4 sn | 52,0 dk / 104,0 sn (paired + varyant + morf) |
| Benzersiz tanım | 5 / 30 (25 tekrar) | **30 / 30 (0 tekrar)** |
| Promosyon | gen_014 (1) | gen_002 (1) |
| Taban (gen_000) | %90 full, p99 3,205, skor 0,5443 | %75 full, p99 3,153, sağlam 2,810, skor 0,5112 |
| Şampiyon kendi koşumu | gen_014: %95, p99 3,240 | gen_002: %90, p99 2,999, sağlam 2,950 |
| Morfoloji | hiç değişmedi | planform (taper 0,9/twist −1,2°) şampiyonda; auto (camber) adaylar elendi |
| Gradyan kanat | 0 koşu | **6 koşu** (wingspan → 14,0 m, alan → 29,65 m²) |
| max G p99 (tüm koşumlar) | 3,18–4,01 | 2,62–6,73 (şampiyon 2,999; 20/27 aday > 3,0) |
| Eşleştirilmiş değerlendirme | yok | var (28 paired tur) |
| Keşif | aynı 4 aksiyon | 6 canlı hedef, yön+ağırlık döngüsü (36 slot) |

## 5. 3B uçak görünümü (timelapse mesh paneli, `2fde706`)

- **Önce:** `#mesh-canvas` 28 nokta / 38 kenarlık düz camgöbeği tel kafes (uçağa benzemiyordu).
- **Sonra:** `timelapse/mesh3d.py` (`derive_surface(mesh)` — mesh JSON'u **değişmez**, sha256 pinleri
  korunur): gövde (19 halka × 12 dilim süper-elips), kanat (`wing.stations`'tan gerçek kord/süpürme/
  `twist_deg`/`z_te_m`, `morph_genes` taper/burulma/kamber/kalınlık), yatay/dikey stabilize, kanopi,
  nozzle (497 köşe, 414 dörtgen + 136 üçgen). `timelapse/build.py`: canvas 2D perspektif yazılım
  renderer'ı (ressam sıralaması, arka yüz eleme, Lambert + speküler, zemin ızgarası/gölge, eksen
  üçlüsü), **sürükle-döndür + tekerlek zoom + çift tık sıfırla + otomatik turntable**, önceki nesil
  hayaleti, bilgi satırı (açıklık/alan/taper/burulma/kamber/…), SVG yedeği ve yer tutucu davranışı
  korunur.
- **Doğrulama:** `artifacts/preview_w8/index.html` ve `artifacts/preview_w9b/index.html` yeni
  görünümle üretildi (1,55 / 1,57 MB); headless Edge ekran görüntüsü
  `%TEMP%\ivmex\w9b_timelapse.png` (panel 4'te %75/%20, gen_000 3B uçak, 30 çip, süre 49,1 sn);
  önce/sonra `%TEMP%\ivmex\w9b_ui\mesh3d_before.png` / `mesh3d_after.png`; etkileşim PointerEvent/
  WheelEvent enjeksiyonuyla ölçüldü (orbit/zoom/çip/çift tık). `tests/test_timelapse_mesh3d.py` (8 test).

## 6. Dürüst sınırlar / açık kalanlar

1. **Evrim kazancı tek promosyonla sınırlı:** gen_002 (gradyan kanat + planform morf + yaw kazancı)
  %75→%90 full yaptı; sonraki 28 adayın hiçbiri geçemedi. Şampiyonun üstünlüğü havuz başına değişiyor
  (seed-45'te net, seed-43'te 2 `hard_landing` yüzünden skor ≈ eşit).
2. **Morf araması tek yönlü:** `morph_step` planform adımını taper'ı hep azaltarak atıyor; şampiyon
  taper 0,9'da kalınca sonraki adaylar hep taper 0,8 (kötü) veya camber (kötü) alıyor. Ters yön
  (taper artırma) veya adım büyüklüğü çeşitliliği yok — sonraki dalga.
3. **Keşif hedefleri periyodik:** 6 hedef × 36 slot; 30 nesilde tanımlar benzersiz ama yapı periyodik
  (5. ziyaretten sonra aynı hedef/yön/ağırlık). Hedef havuzu genişletilmeli (ör. `flare.trigger_altitude_m`
  sayısal karşılığı, `sensor_noise` süzgeç kazancı, `profile` fazları).
4. **max G ≤ 3,0 hedefi sağlanmadı:** şampiyon 2,999 (sınırda); 20/27 aday p99 > 3,0 (çoğu
  `hard_landing`/crash kaynaklı 6,4–6,7). Taban 3,153 (tek `hard_landing`). G ölçümü hâlâ
  `flight_summaries` tabanlı; zihinsel p99 tanımı sözleşme gereği korunuyor, seçim `robust` kullanıyor.
5. **Örnek tanım/JSBSim kalibrasyonu:** `AircraftDefinition.example()` (6400 kg, 2×76000 N) hâlâ
  stok F-16'dan farklı; motor yaması `thrust_scale 0,589 < 0,7` bandı dışında olduğu için atlanıyor
  (stok F100 129 kN ile uçuluyor; manifestte ve sonuçta kayıtlı). Varyantta kütle kırpımı: `mass_kg=6400`
  senaryolarında yakıt alt sınırı (3000 lb) nedeniyle toplam 7761 kg'a çıkıyor.
6. **İniş ek süresi bir model düzeltmesi:** 30 sn, AGL ≤ 500 ft, alçalma koşuluyla sınırlı; gerçek
  `float` (ör. gen0'da 4 senaryo) hâlâ `no_touchdown_float`. Görev profili hâlâ sabit zamanlı (A3
  profili değişmedi); temas hızı hedefi (~150–165 kt) profilde uçulmuyor.
7. **Tier-2 yok**, tüm sonuçlar Tier-1 + tanım varyantı (VLM/NeuralFoil aero scaling; 41 tablonun
  tamamı değil LIFT α-eksenli tablolar + CDDh poları ölçeklenir; VLM yalın kanat; NeuralFoil 2B).
8. **Havuz büyüklüğü 20** (seed başına) — oran gürültüsü yüksek (±%5 adım); turlar arası CRN yok
  (yalnız aynı tur içinde aday-şampiyon aynı havuzda). `run-gens --resume` yok.
9. **Devreden KALAN'lar:** C4 uçuş içi iptal, Tier-2 toplu doğrulama, TLS canlı test, 2FA, telemetri
  arşivleme, akışlı `done_summaries`/breakdown önbelleği, kullanıcı dosyası kilidi + çok makine,
  ileri migration, LQR/MPC, span cezası, held aday RCA hafızası.

## 7. Test, commit ve sürüm

| Adım | Commit | İçerik | Test |
|---|---|---|---|
| B1–B5 dalgası | `b4a93c6` | Tanım-bazlı Tier-1 varyantı, boost/çeşitlilik/canlı aksiyonlar/gradyan, paired seçim + sağlam G + skor dengesi + dedup, VC law + gürültü süzgeci, morf genleri + `morph_step` + aero scaling + mesh | 720 → 845 |
| W9 düzeltmeleri | `c6c88f5` | İniş ek süresi, keşif rotasyonu, morf öneri döngüsü; `test_w9_fixes` 12; `test_multigen` izolasyonu | 857 |
| 3B uçak görünümü | `2fde706` | `timelapse/mesh3d.py`, `timelapse/build.py` renderer, `test_timelapse_mesh3d` 8 | 865 |
| W9 kapanış | bu doküman | README/CHANGELOG/plan/W8 analiz notu, sürüm 0.17.0, tag `v0.17.0` | tam paket + ruff |

Tam paket: **865 passed**, `ruff check .` temiz; `pyproject.toml` + `CITATION.cff` **0.17.0**;
`artifacts/preview_w9b/index.html` (30 nesil, yeni 3B görünüm).
